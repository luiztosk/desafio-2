import { CfnOutput, Stack, StackProps } from 'aws-cdk-lib';
import * as ec2 from 'aws-cdk-lib/aws-ec2';
import * as ecs from 'aws-cdk-lib/aws-ecs';
import * as elbv2 from 'aws-cdk-lib/aws-elasticloadbalancingv2';
import * as apigwv2 from 'aws-cdk-lib/aws-apigatewayv2';
import * as integrations from 'aws-cdk-lib/aws-apigatewayv2-integrations';
import * as authorizers from 'aws-cdk-lib/aws-apigatewayv2-authorizers';
import { Secret } from 'aws-cdk-lib/aws-secretsmanager';
import { Construct } from 'constructs';
import { CognitoStack } from './cognito';
import { KmsStack } from './kms';
import { createFargateApi } from './fargate-api';

export interface BuyerApiStackProps extends StackProps {
  cognitoStack: CognitoStack;
  kmsStack: KmsStack;
  sellerAddressSecret: Secret;
  sellerApiUrl: string;
}

// Buyer API: Fargate service behind an ALB, fronted by an HTTP API with a
// JWT authorizer bound to the Cognito pool (Plan 31 D1–D3). The landed
// buyer contract is POST /chat + PUT /settings; no /tasks routes exist.
export class BuyerApiStack extends Stack {
  public readonly vpc: ec2.Vpc;
  public readonly cluster: ecs.Cluster;
  public readonly taskDefinition: ecs.FargateTaskDefinition;
  public readonly service: ecs.FargateService;
  public readonly loadBalancer: elbv2.ApplicationLoadBalancer;
  public readonly listener: elbv2.ApplicationListener;
  public readonly httpApi: apigwv2.HttpApi;
  // In pinned aws-cdk-lib 2.279.0, HttpJwtAuthorizer lives in the
  // aws-apigatewayv2-authorizers module and binds to routes, creating
  // the AWS::ApiGatewayV2::Authorizer (AuthorizerType JWT) resource.
  public readonly authorizer: authorizers.HttpJwtAuthorizer;
  public readonly apiUrl: string;

  constructor(scope: Construct, id: string, props: BuyerApiStackProps) {
    super(scope, id, props);

    // SYNTH PLACEHOLDER ONLY via the shared helper — MUST NOT be deployed
    // as the application (Plan 31 D2/§5; loud pin in fargate-api.ts).
    const api = createFargateApi(this, {
      containerName: 'buyer-api',
      environment: {
        // Cross-stack generated id (Plan 31 D3).
        X402_KMS_KEY_ID: props.kmsStack.key.keyId,
        // Future-wiring placeholders read by nothing today: literals match
        // the code defaults byte-for-byte (Plan 31 D3, Plan 27).
        TASK_LEDGER_TABLE: 'task-ledger',
        USER_SETTINGS_TABLE: 'user-settings',
        // Future-wiring placeholder read by nothing today (Plan 31 D3).
        SELLER_API_URL: props.sellerApiUrl,
      },
      secrets: {
        SELLER_ADDRESS: ecs.Secret.fromSecretsManager(props.sellerAddressSecret),
      },
    });
    this.vpc = api.vpc;
    this.cluster = api.cluster;
    this.taskDefinition = api.taskDefinition;
    this.service = api.service;
    this.loadBalancer = api.loadBalancer;
    this.listener = api.listener;

    this.httpApi = new apigwv2.HttpApi(this, 'HttpApi');

    const pool = props.cognitoStack.userPool;
    this.authorizer = new authorizers.HttpJwtAuthorizer(
      'JwtAuthorizer',
      `https://cognito-idp.${Stack.of(pool).region}.amazonaws.com/${pool.userPoolId}`,
      {
        jwtAudience: [props.cognitoStack.userPoolClient.userPoolClientId],
        identitySource: ['$request.header.Authorization'],
      },
    );

    // Explicit VPC link on the public subnets: the default would look
    // for private subnets, which this stack deliberately does not create
    // (Plan 31 D2: public subnets only, natGateways 0).
    const vpcLink = this.httpApi.addVpcLink({
      vpc: this.vpc,
      subnets: { subnetType: ec2.SubnetType.PUBLIC },
    });
    const albIntegration = new integrations.HttpAlbIntegration(
      'AlbIntegration',
      this.listener,
      { vpcLink },
    );

    new apigwv2.HttpRoute(this, 'ChatRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with('/chat', apigwv2.HttpMethod.POST),
      integration: albIntegration,
      authorizer: this.authorizer,
    });
    new apigwv2.HttpRoute(this, 'SettingsRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with(
        '/settings',
        apigwv2.HttpMethod.PUT,
      ),
      integration: albIntegration,
      authorizer: this.authorizer,
    });

    this.apiUrl = this.httpApi.apiEndpoint;

    new CfnOutput(this, 'BuyerApiUrl', { value: this.apiUrl });
  }
}
