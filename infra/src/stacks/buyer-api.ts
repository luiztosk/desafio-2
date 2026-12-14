import { ArnFormat, CfnOutput, Duration, Stack, StackProps } from 'aws-cdk-lib';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as ec2 from 'aws-cdk-lib/aws-ec2';
import * as ecs from 'aws-cdk-lib/aws-ecs';
import * as elbv2 from 'aws-cdk-lib/aws-elasticloadbalancingv2';
import * as apigwv2 from 'aws-cdk-lib/aws-apigatewayv2';
import * as integrations from 'aws-cdk-lib/aws-apigatewayv2-integrations';
import * as authorizers from 'aws-cdk-lib/aws-apigatewayv2-authorizers';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as sqs from 'aws-cdk-lib/aws-sqs';
import { Secret } from 'aws-cdk-lib/aws-secretsmanager';
import { Construct } from 'constructs';
import { CognitoStack } from './cognito';
import { KmsStack } from './kms';
import { createFargateApi, REPO_ROOT, RUNTIME_ASSET_EXCLUDES } from './fargate-api';

export interface BuyerApiStackProps extends StackProps {
  cognitoStack: CognitoStack;
  kmsStack: KmsStack;
  sellerAddressSecret: Secret;
  sellerApiUrl: string;
}

// Buyer API: Fargate service behind an ALB, fronted by an HTTP API with a
// JWT authorizer bound to the Cognito pool (Plan 31 D1–D3). The landed
// buyer contract is POST /chat + PUT /settings plus the async chat-task
// endpoints (Plan 63 S2: POST /chat/tasks, GET /chat/tasks/{task_id}).
// Production image built from the repo-root context (Plan 45 D1/D3);
// env per the Plan 45 D4 table; the buyer-payment role is the task role.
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
  public readonly chatTaskQueue: sqs.Queue;
  public readonly chatTaskDlq: sqs.Queue;
  public readonly apiUrl: string;

  constructor(scope: Construct, id: string, props: BuyerApiStackProps) {
    super(scope, id, props);

    // Async chat-task queue + DLQ (Plan 63 S2 §15): FIFO, visibility
    // 660s (worker timeout 600s + 60s grace), 14-day retention,
    // redrive to the DLQ after 3 receives. Created before the Fargate
    // service so the container env can carry the queue URL. This stack
    // always exists in the default synth, so the queue ownership here
    // keeps the lambda-hosting branch a pure consumer (main.ts wiring).
    this.chatTaskDlq = new sqs.Queue(this, 'ChatTaskDlq', {
      queueName: 'buyer-chat-tasks-dlq.fifo',
      fifo: true,
      visibilityTimeout: Duration.seconds(660),
      retentionPeriod: Duration.days(14),
    });
    this.chatTaskQueue = new sqs.Queue(this, 'ChatTaskQueue', {
      queueName: 'buyer-chat-tasks.fifo',
      fifo: true,
      visibilityTimeout: Duration.seconds(660),
      retentionPeriod: Duration.days(14),
      contentBasedDeduplication: false,
      deadLetterQueue: {
        queue: this.chatTaskDlq,
        maxReceiveCount: 3,
      },
    });

    const api = createFargateApi(this, {
      containerName: 'buyer-api',
      image: ecs.ContainerImage.fromAsset(REPO_ROOT, {
        file: 'infra/runtime/buyer-api/Dockerfile',
        exclude: RUNTIME_ASSET_EXCLUDES,
      }),
      healthCheck: { path: '/chat', matcher: '405' },
      taskRole: props.kmsStack.buyerPaymentRole,
      environment: {
        X402_KMS_KEY_ID: props.kmsStack.key.keyId,
        LEDGER_BACKEND: 'dynamo',
        DYNAMODB_TASK_LEDGER_TABLE: 'task-ledger',
        DYNAMODB_USER_SETTINGS_TABLE: 'user-settings',
        SELLER_API_URL: props.sellerApiUrl,
        COGNITO_USER_POOL_ID: props.cognitoStack.userPool.userPoolId,
        COGNITO_USER_POOL_CLIENT_ID:
          props.cognitoStack.userPoolClient.userPoolClientId,
        AWS_REGION: Stack.of(this).region,
        CHAT_TASK_QUEUE_URL: this.chatTaskQueue.queueUrl,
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

    // Ledger reads/writes (Plan 27/32). fromTableName creates no table
    // resource here — Challenge2Stack stays untouched.
    dynamodb.Table.fromTableName(this, 'TaskLedgerTable', 'task-ledger')
      .grantReadWriteData(this.taskDefinition.taskRole);

    // User settings (Plan 62 §6.4): durable per-account settings store
    // behind GET/PUT /settings; same fromTableName pattern as above.
    dynamodb.Table.fromTableName(this, 'UserSettingsTable', 'user-settings')
      .grantReadWriteData(this.taskDefinition.taskRole);

    // Async chat enqueue (Plan 63 S2 §15): SendMessage on the main
    // queue ARN only, on the shared buyer-payment task role (the
    // statement synthesizes into the KmsStack role policy). The ARN
    // is built from pseudo-parameters, not the queue token: a token
    // grant would make KmsStack depend on this stack while this
    // stack already depends on KmsStack (key/role) — a cycle CDK
    // rejects at synth. Same literal-ARN pattern as fromTableName.
    props.kmsStack.buyerPaymentRole.addToPolicy(
      new iam.PolicyStatement({
        actions: ['sqs:SendMessage'],
        resources: [
          Stack.of(this).formatArn({
            service: 'sqs',
            resource: 'buyer-chat-tasks.fifo',
            arnFormat: ArnFormat.NO_RESOURCE_NAME,
          }),
        ],
      }),
    );

    // Admin invites (Plan 55 §D5.2): exactly the three Cognito admin
    // actions on the pool ARN, attached to the shared buyer-payment
    // role (same cross-stack pattern as the ledger grant above). No
    // AdminGetUser — the app learns existence from the create attempt.
    props.kmsStack.buyerPaymentRole.addToPolicy(
      new iam.PolicyStatement({
        actions: [
          'cognito-idp:AdminCreateUser',
          'cognito-idp:AdminAddUserToGroup',
          'cognito-idp:AdminResetUserPassword',
        ],
        resources: [props.cognitoStack.userPool.userPoolArn],
      }),
    );

    // CORS preflight: deployed API lacked Access-Control-Allow-Origin on
    // OPTIONS; restrict to the exact HTTPS web origin only (no wildcard,
    // no plain-HTTP website origin).
    this.httpApi = new apigwv2.HttpApi(this, 'HttpApi', {
      corsPreflight: {
        allowOrigins: [
          'https://desafio2-web-826373215570.s3.amazonaws.com',
        ],
        allowMethods: [
          apigwv2.CorsHttpMethod.GET,
          apigwv2.CorsHttpMethod.POST,
          apigwv2.CorsHttpMethod.PUT,
          apigwv2.CorsHttpMethod.OPTIONS,
        ],
        allowHeaders: ['Authorization', 'Content-Type'],
        exposeHeaders: [],
        maxAge: Duration.seconds(300),
      },
    });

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
    // Settings load (Plan 62 §6.4): same JWT authorizer; the buyer app
    // reads only the token owner's settings (sub from claims).
    new apigwv2.HttpRoute(this, 'SettingsGetRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with(
        '/settings',
        apigwv2.HttpMethod.GET,
      ),
      integration: albIntegration,
      authorizer: this.authorizer,
    });
    // Admin invites (Plan 55 §D5.1): same JWT authorizer, audience
    // unchanged; admin-group enforcement lives in the buyer app.
    new apigwv2.HttpRoute(this, 'InvitesRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with(
        '/admin/invites',
        apigwv2.HttpMethod.POST,
      ),
      integration: albIntegration,
      authorizer: this.authorizer,
    });
    // Admin traces (Plan 59 §D-D): same JWT authorizer, audience
    // unchanged; admin-group enforcement lives in the buyer app.
    new apigwv2.HttpRoute(this, 'TracesRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with(
        '/admin/traces',
        apigwv2.HttpMethod.GET,
      ),
      integration: albIntegration,
      authorizer: this.authorizer,
    });
    // Async chat tasks (Plan 63 S2 §15): same JWT authorizer; the
    // Fargate consumer is deferred, these routes are inert until one
    // exists (claim-once makes consumers safe against each other).
    new apigwv2.HttpRoute(this, 'ChatTaskCreateRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with(
        '/chat/tasks',
        apigwv2.HttpMethod.POST,
      ),
      integration: albIntegration,
      authorizer: this.authorizer,
    });
    new apigwv2.HttpRoute(this, 'ChatTaskGetRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with(
        '/chat/tasks/{task_id}',
        apigwv2.HttpMethod.GET,
      ),
      integration: albIntegration,
      authorizer: this.authorizer,
    });

    this.apiUrl = this.httpApi.apiEndpoint;

    new CfnOutput(this, 'BuyerApiUrl', { value: this.apiUrl });
  }
}
