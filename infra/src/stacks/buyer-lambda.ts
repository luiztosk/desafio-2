import { CfnOutput, Duration, Stack, StackProps } from 'aws-cdk-lib';
import * as apigwv2 from 'aws-cdk-lib/aws-apigatewayv2';
import * as integrations from 'aws-cdk-lib/aws-apigatewayv2-integrations';
import * as authorizers from 'aws-cdk-lib/aws-apigatewayv2-authorizers';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as sqs from 'aws-cdk-lib/aws-sqs';
import { Secret } from 'aws-cdk-lib/aws-secretsmanager';
import { Construct } from 'constructs';
import { CognitoStack } from './cognito';
import { KmsStack } from './kms';
import { BuyerWsStack } from './buyer-ws';
import { REPO_ROOT, RUNTIME_ASSET_EXCLUDES } from './fargate-api';

export interface BuyerLambdaStackProps extends StackProps {
  cognitoStack: CognitoStack;
  kmsStack: KmsStack;
  wsStack: BuyerWsStack;
  sellerAddressSecret: Secret;
  sellerApiUrl: string;
}

// Plan 63 §17: this stack owns its Lambda-path chat-task queue pair (the
// Fargate pair lives in BuyerApiStack under distinct -fargate names, and
// the KmsStack role grants carry both literals) so BuyerLambdaStack is
// dependency-free of SellerApiStack and BuyerApiStack. Single-sourced
// here; the jest suites pin the exact literals, so a drift fails a
// template assertion.
const LAMBDA_CHAT_TASK_QUEUE_NAME = 'buyer-chat-tasks.fifo';
const LAMBDA_CHAT_TASK_DLQ_NAME = 'buyer-chat-tasks-dlq.fifo';

// Buyer API on Lambda + HTTP API (Plan 52 D1/D5/D6): a dedicated Lambda
// image (Plan 52 §9 — public.ecr.aws/lambda/python base with the Runtime
// Interface Client, CMD app.handler in the image; the CDK cmd override
// below pins the same handler at deploy time). The Fargate
// python:slim+uvicorn image cannot start under Lambda
// (Runtime.InvalidEntrypoint). The
// execution role is the deployed buyer-payment role (extended for
// Lambda trust in KmsStack when gated), so the pre-existing key-policy
// kms:Sign grant and the Plan 45 ledger grant cover this path unchanged.
// SELLER_API_URL points at the Lambda seller (Plan 52 D1), never the
// Fargate ALB. JWT authorizer mirrors BuyerApiStack verbatim.
// The async chat worker (Plan 63 S2) is the second Function below.
export class BuyerLambdaStack extends Stack {
  public readonly lambdaFunction: lambda.Function;
  public readonly workerFunction: lambda.Function;
  public readonly chatTaskQueue: sqs.Queue;
  public readonly chatTaskDlq: sqs.Queue;
  public readonly httpApi: apigwv2.HttpApi;
  public readonly authorizer: authorizers.HttpJwtAuthorizer;
  public readonly apiUrl: string;

  constructor(scope: Construct, id: string, props: BuyerLambdaStackProps) {
    super(scope, id, props);

    const role = props.kmsStack.buyerPaymentRole;
    role.addManagedPolicy(
      iam.ManagedPolicy.fromAwsManagedPolicyName(
        'service-role/AWSLambdaBasicExecutionRole',
      ),
    );
    props.sellerAddressSecret.grantRead(role);

    // Task-ledger grant (Plan 59 §D-D.3): explicit in this stack so the
    // Lambda variant is correct standalone, mirroring BuyerApiStack.
    // fromTableName creates no table resource here.
    dynamodb.Table.fromTableName(this, 'TaskLedgerTable', 'task-ledger')
      .grantReadWriteData(role);

    // User settings (Plan 62 §6.4): durable per-account settings store
    // behind GET/PUT /settings; same fromTableName pattern as above.
    dynamodb.Table.fromTableName(this, 'UserSettingsTable', 'user-settings')
      .grantReadWriteData(role);

    // WS connections (Plan 67 §16): worker queries by user_id-index and
    // deletes on Gone; explicit statements, no grant helper.
    // fromTableName creates no table resource here.
    const wsConnectionsTable = dynamodb.Table.fromTableName(
      this,
      'WsConnectionsTable',
      'ws-connections',
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        actions: ['dynamodb:Query'],
        resources: [
          wsConnectionsTable.tableArn,
          `${wsConnectionsTable.tableArn}/index/user_id-index`,
        ],
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        actions: ['dynamodb:DeleteItem'],
        resources: [wsConnectionsTable.tableArn],
      }),
    );

    // Async chat-task queue + DLQ (Plan 63 S2 §15 numbers, §17 ownership):
    // FIFO, visibility 660s (worker timeout 600s + 60s grace), 14-day
    // retention, redrive to the DLQ after 3 receives. Owned here so the
    // Lambda variant never depends on BuyerApiStack/SellerApiStack.
    // Created before the functions so the env and the ESM can reference
    // the own-stack queue intrinsically (same-stack Ref, never an
    // import). The shared-role SQS grants (SendMessage + consume set on
    // both queue ARNs) live on KmsStack as literals — a token grant into
    // KmsStack for a queue owned by the granting stack would cycle.
    this.chatTaskDlq = new sqs.Queue(this, 'ChatTaskDlq', {
      queueName: LAMBDA_CHAT_TASK_DLQ_NAME,
      fifo: true,
      visibilityTimeout: Duration.seconds(660),
      retentionPeriod: Duration.days(14),
    });
    this.chatTaskQueue = new sqs.Queue(this, 'ChatTaskQueue', {
      queueName: LAMBDA_CHAT_TASK_QUEUE_NAME,
      fifo: true,
      visibilityTimeout: Duration.seconds(660),
      retentionPeriod: Duration.days(14),
      contentBasedDeduplication: false,
      deadLetterQueue: {
        queue: this.chatTaskDlq,
        maxReceiveCount: 3,
      },
    });

    // Admin invites (Plan 55 §D5.2): exactly the three Cognito admin
    // actions on the pool ARN on the shared buyer-payment role (same
    // cross-stack pattern as the secret grant above; no AdminGetUser).
    role.addToPolicy(
      new iam.PolicyStatement({
        actions: [
          'cognito-idp:AdminCreateUser',
          'cognito-idp:AdminAddUserToGroup',
          'cognito-idp:AdminResetUserPassword',
        ],
        resources: [props.cognitoStack.userPool.userPoolArn],
      }),
    );

    // Shared env for the API function (Plan 63 S2 §15: 9 keys,
    // CHAT_TASK_QUEUE_URL on both). AWS_REGION stays out: the Lambda
    // runtime injects it (reserved key, see below). The worker adds
    // the two WS keys (Plan 67 §16); the API Function keeps exactly 9.
    const functionEnvironment = {
      X402_KMS_KEY_ID: props.kmsStack.key.keyId,
      LEDGER_BACKEND: 'dynamo',
      DYNAMODB_TASK_LEDGER_TABLE: 'task-ledger',
      DYNAMODB_USER_SETTINGS_TABLE: 'user-settings',
      SELLER_API_URL: props.sellerApiUrl,
      COGNITO_USER_POOL_ID: props.cognitoStack.userPool.userPoolId,
      COGNITO_USER_POOL_CLIENT_ID:
        props.cognitoStack.userPoolClient.userPoolClientId,
      SELLER_ADDRESS_SECRET_ARN: props.sellerAddressSecret.secretArn,
      CHAT_TASK_QUEUE_URL: this.chatTaskQueue.queueUrl,
    };

    this.lambdaFunction = new lambda.Function(this, 'Function', {
      // Lib 2.279.0: see seller-lambda.ts — AssetImageCode is the
      // Code-subclass factory (DockerImageCode serves
      // DockerImageFunction only); cmd override probed at synth.
      code: new lambda.AssetImageCode(REPO_ROOT, {
        file: 'infra/runtime/buyer-lambda/Dockerfile',
        exclude: RUNTIME_ASSET_EXCLUDES,
        cmd: ['app.handler'],
      }),
      runtime: lambda.Runtime.FROM_IMAGE,
      handler: lambda.Handler.FROM_IMAGE,
      role,
      memorySize: 1024,
      timeout: Duration.seconds(29),
      architecture: lambda.Architecture.X86_64,
      environment: functionEnvironment,
    });

    // Async chat worker (Plan 63 S2 §15): same buyer image family via
    // the buyer-worker variant, second Function on the shared role.
    // Timeout 600s < queue visibility 660s; reserved concurrency 10
    // caps runaway fan-out. Partial-batch reporting stays disabled.
    this.workerFunction = new lambda.Function(this, 'WorkerFunction', {
      code: new lambda.AssetImageCode(REPO_ROOT, {
        file: 'infra/runtime/buyer-worker/Dockerfile',
        exclude: RUNTIME_ASSET_EXCLUDES,
        cmd: ['app.worker_handler'],
      }),
      runtime: lambda.Runtime.FROM_IMAGE,
      handler: lambda.Handler.FROM_IMAGE,
      role,
      memorySize: 1024,
      timeout: Duration.seconds(600),
      architecture: lambda.Architecture.X86_64,
      reservedConcurrentExecutions: 10,
      environment: {
        ...functionEnvironment,
        WS_API_ENDPOINT: props.wsStack.wsUrl,
        DYNAMODB_WS_CONNECTIONS_TABLE: 'ws-connections',
      },
    });

    // ESM consume (Plan 63 S2 §15): batch size 1 (one turn per
    // invocation), batching window 0 (no low-traffic delay; FIFO
    // forces 0 and CDK 2.279 rejects the L2 window prop there, so
    // the mapping is the L1 construct). EventSourceArn is this
    // stack's own queue (same-stack Ref, never an import — §17).
    // The worker consume rights live on KmsStack as literals (above).
    new lambda.CfnEventSourceMapping(this, 'WorkerEventSource', {
      eventSourceArn: this.chatTaskQueue.queueArn,
      functionName: this.workerFunction.functionArn,
      batchSize: 1,
      maximumBatchingWindowInSeconds: 0,
    });

    // Lambda runtime injects AWS_REGION and other reserved variables
    // itself; reserved keys must never be set in template env —
    // CreateFunction rejects them (live CREATE_FAILED, 2026-12-13).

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
          apigwv2.CorsHttpMethod.PATCH,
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

    const integration = new integrations.HttpLambdaIntegration(
      'LambdaIntegration',
      this.lambdaFunction,
      {
        payloadFormatVersion: apigwv2.PayloadFormatVersion.VERSION_2_0,
      },
    );

    new apigwv2.HttpRoute(this, 'ChatRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with('/chat', apigwv2.HttpMethod.POST),
      integration,
      authorizer: this.authorizer,
    });
    new apigwv2.HttpRoute(this, 'SettingsRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with(
        '/settings',
        apigwv2.HttpMethod.PUT,
      ),
      integration,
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
      integration,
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
      integration,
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
      integration,
      authorizer: this.authorizer,
    });
    // Persistence reads (Plan 69 §D-H): same JWT authorizer, audience
    // unchanged; owner scoping lives in the buyer app (sub from claims).
    new apigwv2.HttpRoute(this, 'SessionsRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with('/sessions', apigwv2.HttpMethod.GET),
      integration,
      authorizer: this.authorizer,
    });
    // Session detail (Plan 69 §D-H): same JWT authorizer, audience
    // unchanged; ownership enforcement lives in the buyer app.
    new apigwv2.HttpRoute(this, 'SessionDetailRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with(
        '/sessions/{session_id}',
        apigwv2.HttpMethod.GET,
      ),
      integration,
      authorizer: this.authorizer,
    });
    // Session star toggle (PR #175, Plan 80 §B.7.8): same JWT
    // authorizer, audience unchanged; own-scope enforcement lives in
    // the buyer app. Registered here with the PATCH CORS method above
    // so the browser star call passes preflight (gap class #77/#110).
    new apigwv2.HttpRoute(this, 'SessionPatchRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with(
        '/sessions/{session_id}',
        apigwv2.HttpMethod.PATCH,
      ),
      integration,
      authorizer: this.authorizer,
    });
    // Async chat tasks (Plan 63 S2 §15): same JWT authorizer on the
    // API integration; the worker Function has no HTTP route.
    new apigwv2.HttpRoute(this, 'ChatTaskCreateRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with(
        '/chat/tasks',
        apigwv2.HttpMethod.POST,
      ),
      integration,
      authorizer: this.authorizer,
    });
    new apigwv2.HttpRoute(this, 'ChatTaskGetRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with(
        '/chat/tasks/{task_id}',
        apigwv2.HttpMethod.GET,
      ),
      integration,
      authorizer: this.authorizer,
    });
    // Own traces (Plan 69 §D-H): same JWT authorizer, audience
    // unchanged; owner scoping lives in the buyer app (sub from claims).
    new apigwv2.HttpRoute(this, 'OwnTracesRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with('/traces', apigwv2.HttpMethod.GET),
      integration,
      authorizer: this.authorizer,
    });
    // Tool catalog (PR #170): same JWT authorizer; enabled flags derive
    // from the caller's disabled_tools in the buyer app.
    new apigwv2.HttpRoute(this, 'ToolsRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with('/tools', apigwv2.HttpMethod.GET),
      integration,
      authorizer: this.authorizer,
    });

    this.apiUrl = this.httpApi.apiEndpoint;

    new CfnOutput(this, 'BuyerLambdaApiUrl', { value: this.apiUrl });
  }
}
