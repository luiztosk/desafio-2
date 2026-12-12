import { CfnOutput, Stack, StackProps } from 'aws-cdk-lib';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as ec2 from 'aws-cdk-lib/aws-ec2';
import * as ecs from 'aws-cdk-lib/aws-ecs';
import * as elbv2 from 'aws-cdk-lib/aws-elasticloadbalancingv2';
import { Secret } from 'aws-cdk-lib/aws-secretsmanager';
import { Construct } from 'constructs';
import { createFargateApi, REPO_ROOT, RUNTIME_ASSET_EXCLUDES } from './fargate-api';

export interface SellerApiStackProps extends StackProps {
  sellerAddressSecret: Secret;
  cdpCredentialsSecret: Secret;
}

// Public, internet-facing Fargate service behind an ALB (Plan 31 D2/D3).
// No Cognito: the seller API is intentionally public (Plan 08 §2.5).
// Production image built from the repo-root context (Plan 45 D1/D3);
// env/secrets per the Plan 45 D4 tables.
export class SellerApiStack extends Stack {
  public readonly vpc: ec2.Vpc;
  public readonly cluster: ecs.Cluster;
  public readonly taskDefinition: ecs.FargateTaskDefinition;
  public readonly service: ecs.FargateService;
  public readonly loadBalancer: elbv2.ApplicationLoadBalancer;
  public readonly listener: elbv2.ApplicationListener;
  public readonly apiUrl: string;

  constructor(scope: Construct, id: string, props: SellerApiStackProps) {
    super(scope, id, props);

    const api = createFargateApi(this, {
      containerName: 'seller-api',
      image: ecs.ContainerImage.fromAsset(REPO_ROOT, {
        file: 'infra/runtime/seller-api/Dockerfile',
        exclude: RUNTIME_ASSET_EXCLUDES,
      }),
      healthCheck: { path: '/offers', matcher: '200' },
      environment: {
        AWS_REGION: Stack.of(this).region,
        SELLER_CATALOG_BACKEND: 'dynamo',
        DYNAMODB_PRODUCT_CATALOG_TABLE: 'product-catalog',
        DYNAMODB_COUPONS_TABLE: 'coupons',
      },
      secrets: {
        SELLER_ADDRESS: ecs.Secret.fromSecretsManager(props.sellerAddressSecret),
        CDP_API_KEY_ID: ecs.Secret.fromSecretsManager(
          props.cdpCredentialsSecret,
          'CDP_API_KEY_ID',
        ),
        CDP_API_KEY_SECRET: ecs.Secret.fromSecretsManager(
          props.cdpCredentialsSecret,
          'CDP_API_KEY_SECRET',
        ),
      },
    });
    this.vpc = api.vpc;
    this.cluster = api.cluster;
    this.taskDefinition = api.taskDefinition;
    this.service = api.service;
    this.loadBalancer = api.loadBalancer;
    this.listener = api.listener;

    // Catalog read path (Plan 34): the source reads via GetItem + Scan;
    // grantReadData is lib 2.279.0's read grant (wider read-only set,
    // Plan 45 note (d)). fromTableName creates no table resource here —
    // Challenge2Stack stays untouched.
    dynamodb.Table.fromTableName(this, 'ProductCatalogTable', 'product-catalog')
      .grantReadData(this.taskDefinition.taskRole);
    dynamodb.Table.fromTableName(this, 'CouponsTable', 'coupons')
      .grantReadData(this.taskDefinition.taskRole);

    this.apiUrl = `http://${this.loadBalancer.loadBalancerDnsName}`;

    new CfnOutput(this, 'SellerApiUrl', { value: this.apiUrl });
  }
}
