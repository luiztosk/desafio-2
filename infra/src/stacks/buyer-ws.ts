import * as path from 'node:path';
import {
  ArnFormat,
  CfnOutput,
  Duration,
  RemovalPolicy,
  Stack,
  StackProps,
} from 'aws-cdk-lib';
import * as apigwv2 from 'aws-cdk-lib/aws-apigatewayv2';
import * as authorizers from 'aws-cdk-lib/aws-apigatewayv2-authorizers';
import * as integrations from 'aws-cdk-lib/aws-apigatewayv2-integrations';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as logs from 'aws-cdk-lib/aws-logs';
import { AccessLogFormat } from 'aws-cdk-lib/aws-apigateway';
import { Construct } from 'constructs';
import { CognitoStack } from './cognito';
import { KmsStack } from './kms';
import { REPO_ROOT } from './fargate-api';

export interface BuyerWsStackProps extends StackProps {
  cognitoStack: CognitoStack;
  kmsStack: KmsStack;
}

// Buyer WebSocket infra (Plan 67 S5a): dedicated connections table,
// $connect-only Lambda REQUEST authorizer (Cognito ID token in the
// query string — browsers cannot set WS handshake headers, and CDK
// L2 exposes no cache TTL for WS authorizers), and a stub $default.
// Seller/buyer HTTP APIs are unchanged.
export class BuyerWsStack extends Stack {
  public readonly connectionsTable: dynamodb.Table;
  public readonly wsApi: apigwv2.WebSocketApi;
  public readonly wsStage: apigwv2.WebSocketStage;
  public readonly wsUrl: string;

  constructor(scope: Construct, id: string, props: BuyerWsStackProps) {
    super(scope, id, props);

    this.connectionsTable = new dynamodb.Table(this, 'WsConnections', {
      tableName: 'ws-connections',
      partitionKey: { name: 'connection_id', type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      encryption: dynamodb.TableEncryption.AWS_MANAGED,
      removalPolicy: RemovalPolicy.RETAIN,
      timeToLiveAttribute: 'expires_at',
    });
    this.connectionsTable.addGlobalSecondaryIndex({
      indexName: 'user_id-index',
      partitionKey: { name: 'user_id', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'connection_id', type: dynamodb.AttributeType.STRING },
    });

    const code = lambda.Code.fromAsset(
      path.join(REPO_ROOT, 'infra/runtime/ws'),
    );
    const fnProps = {
      code,
      runtime: lambda.Runtime.NODEJS_20_X,
      memorySize: 256,
      timeout: Duration.seconds(10),
      architecture: lambda.Architecture.X86_64,
    };

    const authorizerFn = new lambda.Function(this, 'AuthorizerFunction', {
      ...fnProps,
      handler: 'authorizer.handler',
      environment: {
        COGNITO_USER_POOL_ID: props.cognitoStack.userPool.userPoolId,
        COGNITO_USER_POOL_CLIENT_ID:
          props.cognitoStack.userPoolClient.userPoolClientId,
      },
    });

    const tableFunction = (
      constructId: string,
      handler: string,
      action: string,
    ): lambda.Function => {
      const fn = new lambda.Function(this, constructId, {
        ...fnProps,
        handler,
        environment: {
          DYNAMODB_WS_CONNECTIONS_TABLE: this.connectionsTable.tableName,
        },
      });
      fn.addToRolePolicy(
        new iam.PolicyStatement({
          actions: [action],
          resources: [this.connectionsTable.tableArn],
        }),
      );
      return fn;
    };

    const connectFn = tableFunction(
      'ConnectFunction',
      'handlers.connect',
      'dynamodb:PutItem',
    );
    const disconnectFn = tableFunction(
      'DisconnectFunction',
      'handlers.disconnect',
      'dynamodb:DeleteItem',
    );

    const defaultFn = new lambda.Function(this, 'DefaultFunction', {
      ...fnProps,
      handler: 'handlers.defaultMessage',
    });

    this.wsApi = new apigwv2.WebSocketApi(this, 'WsApi', {
      apiName: 'buyer-ws',
    });

    const connectAuthorizer = new authorizers.WebSocketLambdaAuthorizer(
      'ConnectAuthorizer',
      authorizerFn,
      { identitySource: ['route.request.querystring.token'] },
    );

    const routes: Array<{
      routeKey: string;
      integrationId: string;
      fn: lambda.Function;
      authorizer?: authorizers.WebSocketLambdaAuthorizer;
    }> = [
      {
        routeKey: '$connect',
        integrationId: 'ConnectIntegration',
        fn: connectFn,
        authorizer: connectAuthorizer,
      },
      {
        routeKey: '$disconnect',
        integrationId: 'DisconnectIntegration',
        fn: disconnectFn,
      },
      {
        routeKey: '$default',
        integrationId: 'DefaultIntegration',
        fn: defaultFn,
      },
    ];
    for (const route of routes) {
      this.wsApi.addRoute(route.routeKey, {
        integration: new integrations.WebSocketLambdaIntegration(
          route.integrationId,
          route.fn,
        ),
        ...(route.authorizer ? { authorizer: route.authorizer } : {}),
      });
    }

    const accessLogGroup = new logs.LogGroup(this, 'AccessLogGroup', {
      retention: logs.RetentionDays.ONE_WEEK,
    });

    this.wsStage = new apigwv2.WebSocketStage(this, 'WsStage', {
      webSocketApi: this.wsApi,
      stageName: 'prod',
      autoDeploy: true,
      accessLogSettings: {
        destination: new apigwv2.LogGroupLogDestination(accessLogGroup),
        // Token-safe minimal format: must include $context.requestId
        // (CDK validation) and contains neither querystring nor header
        // fields, so the handshake token is never written to access logs.
        format: AccessLogFormat.custom(
          '$context.requestId $context.requestTime $context.eventType $context.routeKey $context.connectionId $context.status',
        ),
      },
    });

    // Worker grant (Plan 67 §13.3): CDK grantManageConnections renders
    // <api-arn>/*/*/@connections/* and stage.grantManagementApiAccess
    // renders <api-arn>/prod/*/@connections/* — both broader than the
    // frozen /prod/POST/@connections shape. Use the equivalent explicit
    // statement §13.3 allows instead.
    props.kmsStack.buyerPaymentRole.addToPolicy(
      new iam.PolicyStatement({
        actions: ['execute-api:ManageConnections'],
        resources: [
          Stack.of(this).formatArn({
            service: 'execute-api',
            resource: `${this.wsApi.apiId}/prod/POST/@connections/*`,
            arnFormat: ArnFormat.SLASH_RESOURCE_NAME,
          }),
        ],
      }),
    );

    this.wsUrl = `${this.wsApi.apiId}.execute-api.${Stack.of(this).region}.${Stack.of(this).urlSuffix}/prod`;

    new CfnOutput(this, 'BuyerWsUrl', {
      value: this.wsUrl,
    });
  }
}
