import { CfnOutput, Duration, Stack, StackProps } from 'aws-cdk-lib';
import * as apigwv2 from 'aws-cdk-lib/aws-apigatewayv2';
import * as integrations from 'aws-cdk-lib/aws-apigatewayv2-integrations';
import * as authorizers from 'aws-cdk-lib/aws-apigatewayv2-authorizers';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import { Secret } from 'aws-cdk-lib/aws-secretsmanager';
import { Construct } from 'constructs';
import { CognitoStack } from './cognito';
import { KmsStack } from './kms';
import { REPO_ROOT, RUNTIME_ASSET_EXCLUDES } from './fargate-api';

export interface BuyerLambdaStackProps extends StackProps {
  cognitoStack: CognitoStack;
  kmsStack: KmsStack;
  sellerAddressSecret: Secret;
  sellerApiUrl: string;
}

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
export class BuyerLambdaStack extends Stack {
  public readonly lambdaFunction: lambda.Function;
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
      environment: {
        X402_KMS_KEY_ID: props.kmsStack.key.keyId,
        LEDGER_BACKEND: 'dynamo',
        DYNAMODB_TASK_LEDGER_TABLE: 'task-ledger',
        DYNAMODB_USER_SETTINGS_TABLE: 'user-settings',
        SELLER_API_URL: props.sellerApiUrl,
        COGNITO_USER_POOL_ID: props.cognitoStack.userPool.userPoolId,
        COGNITO_USER_POOL_CLIENT_ID:
          props.cognitoStack.userPoolClient.userPoolClientId,
        SELLER_ADDRESS_SECRET_ARN: props.sellerAddressSecret.secretArn,
      },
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
    // Own traces (Plan 69 §D-H): same JWT authorizer, audience
    // unchanged; owner scoping lives in the buyer app (sub from claims).
    new apigwv2.HttpRoute(this, 'OwnTracesRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with('/traces', apigwv2.HttpMethod.GET),
      integration,
      authorizer: this.authorizer,
    });

    this.apiUrl = this.httpApi.apiEndpoint;

    new CfnOutput(this, 'BuyerLambdaApiUrl', { value: this.apiUrl });
  }
}
