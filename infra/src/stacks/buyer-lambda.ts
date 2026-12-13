import { CfnOutput, Duration, Stack, StackProps } from 'aws-cdk-lib';
import * as apigwv2 from 'aws-cdk-lib/aws-apigatewayv2';
import * as integrations from 'aws-cdk-lib/aws-apigatewayv2-integrations';
import * as authorizers from 'aws-cdk-lib/aws-apigatewayv2-authorizers';
import * as iam from 'aws-cdk-lib/aws-iam';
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

// Buyer API on Lambda + HTTP API (Plan 52 D1/D5/D6): the same Plan 45
// image as the Fargate path, CMD overridden to the Mangum handler. The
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

    this.lambdaFunction = new lambda.Function(this, 'Function', {
      // Lib 2.279.0: see seller-lambda.ts — AssetImageCode is the
      // Code-subclass factory (DockerImageCode serves
      // DockerImageFunction only); cmd override probed at synth.
      code: new lambda.AssetImageCode(REPO_ROOT, {
        file: 'infra/runtime/buyer-api/Dockerfile',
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
        SELLER_API_URL: props.sellerApiUrl,
        COGNITO_USER_POOL_ID: props.cognitoStack.userPool.userPoolId,
        COGNITO_USER_POOL_CLIENT_ID:
          props.cognitoStack.userPoolClient.userPoolClientId,
        SELLER_ADDRESS_SECRET_ARN: props.sellerAddressSecret.secretArn,
      },
    });

    // Lib 2.279.0 rejects AWS_REGION as a manual Lambda env
    // (reserved-key throw in addEnvironment); the D7-pinned
    // Stack-region intrinsic is rendered via Cfn property
    // override instead — template-identical (synth warning only).
    (this.lambdaFunction.node.defaultChild as lambda.CfnFunction)
      .addPropertyOverride(
        'Environment.Variables.AWS_REGION',
        Stack.of(this).region,
      );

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

    this.apiUrl = this.httpApi.apiEndpoint;

    new CfnOutput(this, 'BuyerLambdaApiUrl', { value: this.apiUrl });
  }
}
