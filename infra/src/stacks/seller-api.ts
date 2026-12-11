import { CfnOutput, Stack, StackProps } from 'aws-cdk-lib';
import * as ec2 from 'aws-cdk-lib/aws-ec2';
import * as ecs from 'aws-cdk-lib/aws-ecs';
import * as elbv2 from 'aws-cdk-lib/aws-elasticloadbalancingv2';
import { Secret } from 'aws-cdk-lib/aws-secretsmanager';
import { Construct } from 'constructs';
import { createFargateApi } from './fargate-api';

export interface SellerApiStackProps extends StackProps {
  sellerAddressSecret: Secret;
}

// Public, internet-facing Fargate service behind an ALB (Plan 31 D2/D3).
// No Cognito: the seller API is intentionally public (Plan 08 §2.5).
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

    // SYNTH PLACEHOLDER ONLY via the shared helper — MUST NOT be deployed
    // as the application (Plan 31 D2/§5; loud pin in fargate-api.ts).
    const api = createFargateApi(this, {
      containerName: 'seller-api',
      secrets: {
        // Value enters only from Secrets Manager at runtime; never env,
        // never a literal (Plan 31 D3). FACILITATOR_URL is omitted on
        // purpose: the code defaults it (Plan 31 D3).
        SELLER_ADDRESS: ecs.Secret.fromSecretsManager(props.sellerAddressSecret),
      },
    });
    this.vpc = api.vpc;
    this.cluster = api.cluster;
    this.taskDefinition = api.taskDefinition;
    this.service = api.service;
    this.loadBalancer = api.loadBalancer;
    this.listener = api.listener;

    this.apiUrl = `http://${this.loadBalancer.loadBalancerDnsName}`;

    new CfnOutput(this, 'SellerApiUrl', { value: this.apiUrl });
  }
}
