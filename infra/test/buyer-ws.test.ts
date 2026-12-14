import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { App } from 'aws-cdk-lib';
import { Template } from 'aws-cdk-lib/assertions';
import { CognitoStack } from '../src/stacks/cognito';
import { KmsStack } from '../src/stacks/kms';
import { BuyerWsStack } from '../src/stacks/buyer-ws';

// Buyer WebSocket infra (Plan 67 S5a §13.4). Standalone App mirroring
// lambda-stacks.test.ts helpers locally: foundations + BuyerWsStack
// only (no Fargate/Lambda HTTP stacks), so the ManageConnections
// statement in the KmsStack template can only come from BuyerWsStack.

const app = new App();
const cognitoStack = new CognitoStack(app, 'CognitoStack');
const kmsStack = new KmsStack(app, 'KmsStack', { allowLambdaSign: true });
const wsStack = new BuyerWsStack(app, 'BuyerWsStack', {
  cognitoStack,
  kmsStack,
});

const wsTemplate = Template.fromStack(wsStack).toJSON() as TemplateJson;
const kmsTemplate = Template.fromStack(kmsStack).toJSON() as TemplateJson;

interface TemplateJson {
  Resources?: Record<string, ResourceJson>;
  Outputs?: Record<string, unknown>;
  [key: string]: unknown;
}

interface ResourceJson {
  Type: string;
  Properties?: Record<string, any>;
  DeletionPolicy?: string;
  [key: string]: unknown;
}

function resourcesOfType(
  template: TemplateJson,
  type: string,
): Array<[string, ResourceJson]> {
  return Object.entries(template.Resources ?? {}).filter(
    ([, resource]) => resource.Type === type,
  );
}

function countOfType(template: TemplateJson, type: string): number {
  return resourcesOfType(template, type).length;
}

function onlyResource(
  template: TemplateJson,
  type: string,
): [string, ResourceJson] {
  const found = resourcesOfType(template, type);
  assert.equal(found.length, 1, `expected exactly one ${type}`);
  return found[0];
}

function asArray(value: unknown): unknown[] {
  if (value === undefined) return [];
  return Array.isArray(value) ? value : [value];
}

function functionsByHandler(): Map<string, [string, ResourceJson]> {
  const byHandler = new Map<string, [string, ResourceJson]>();
  for (const entry of resourcesOfType(wsTemplate, 'AWS::Lambda::Function')) {
    const handler = entry[1].Properties?.Handler as string;
    assert.equal(typeof handler, 'string', 'every function must set Handler');
    byHandler.set(handler, entry);
  }
  return byHandler;
}

function functionByHandler(handler: string): [string, ResourceJson] {
  const found = functionsByHandler().get(handler);
  assert.ok(found, `missing function with handler ${handler}`);
  return found;
}

function envOf(handler: string): Record<string, any> {
  const [, fn] = functionByHandler(handler);
  return fn.Properties?.Environment?.Variables ?? {};
}

// Reserved Lambda env keys — same discipline as lambda-stacks.test.ts:
// CreateFunction rejects reserved keys; the runtime injects them.
const RESERVED_LAMBDA_ENV_KEYS = new Set([
  '_HANDLER',
  '_X_AMZN_TRACE_ID',
  'AWS_ACCESS_KEY',
  'AWS_ACCESS_KEY_ID',
  'AWS_DEFAULT_REGION',
  'AWS_EXECUTION_ENV',
  'AWS_LAMBDA_FUNCTION_MEMORY_SIZE',
  'AWS_LAMBDA_FUNCTION_NAME',
  'AWS_LAMBDA_FUNCTION_VERSION',
  'AWS_LAMBDA_INITIALIZATION_TYPE',
  'AWS_LAMBDA_LOG_GROUP_NAME',
  'AWS_LAMBDA_LOG_STREAM_NAME',
  'AWS_LAMBDA_MAX_CONCURRENCY',
  'AWS_LAMBDA_METADATA_API',
  'AWS_LAMBDA_METADATA_TOKEN',
  'AWS_LAMBDA_RUNTIME_API',
  'AWS_REGION',
  'AWS_SECRET_ACCESS_KEY',
  'AWS_SECURITY_TOKEN',
  'AWS_SESSION_TOKEN',
  'LAMBDA_RUNTIME_DIR',
  'LAMBDA_TASK_ROOT',
]);

function policyStatements(
  template: TemplateJson,
): Array<Record<string, any>> {
  const statements: Array<Record<string, any>> = [];
  for (const [, policy] of resourcesOfType(template, 'AWS::IAM::Policy')) {
    for (const statement of asArray(
      policy.Properties?.PolicyDocument?.Statement,
    )) {
      statements.push(statement as Record<string, any>);
    }
  }
  return statements;
}

const FORBIDDEN_PREFIXES = [
  'AWS::ElasticLoadBalancing::',
  'AWS::ElasticLoadBalancingV2::',
  'AWS::ECS::',
  'AWS::EC2::',
  'AWS::CloudFront::',
];

describe('buyer ws stack (Plan 67 S5a §13.4)', () => {
  it('has exactly 1 WEBSOCKET Api, 1 prod auto-deployed Stage, 3 routes, 1 REQUEST authorizer, 1 table', () => {
    assert.equal(countOfType(wsTemplate, 'AWS::ApiGatewayV2::Api'), 1);
    assert.equal(countOfType(wsTemplate, 'AWS::ApiGateway::RestApi'), 0);
    const [, api] = onlyResource(wsTemplate, 'AWS::ApiGatewayV2::Api');
    assert.equal(api.Properties?.ProtocolType, 'WEBSOCKET');
    assert.equal(
      'CorsConfiguration' in (api.Properties ?? {}),
      false,
      'WS Api must carry no CorsConfiguration',
    );

    assert.equal(countOfType(wsTemplate, 'AWS::ApiGatewayV2::Stage'), 1);
    const [, stage] = onlyResource(wsTemplate, 'AWS::ApiGatewayV2::Stage');
    assert.equal(stage.Properties?.StageName, 'prod');
    assert.equal(stage.Properties?.AutoDeploy, true);

    const routeKeys = resourcesOfType(wsTemplate, 'AWS::ApiGatewayV2::Route')
      .map(([, r]) => r.Properties?.RouteKey)
      .sort();
    assert.deepEqual(routeKeys, ['$connect', '$default', '$disconnect']);

    assert.equal(countOfType(wsTemplate, 'AWS::ApiGatewayV2::Authorizer'), 1);
    const [, authorizer] = onlyResource(
      wsTemplate,
      'AWS::ApiGatewayV2::Authorizer',
    );
    assert.equal(authorizer.Properties?.AuthorizerType, 'REQUEST');
    assert.deepEqual(asArray(authorizer.Properties?.IdentitySource), [
      'route.request.querystring.token',
    ]);

    assert.equal(countOfType(wsTemplate, 'AWS::DynamoDB::Table'), 1);
  });

  it('attaches the authorizer only to $connect', () => {
    const [authorizerId] = onlyResource(
      wsTemplate,
      'AWS::ApiGatewayV2::Authorizer',
    );
    const routes = resourcesOfType(wsTemplate, 'AWS::ApiGatewayV2::Route');
    const connect = routes.filter(
      ([, r]) => r.Properties?.RouteKey === '$connect',
    );
    assert.equal(connect.length, 1);
    assert.ok(
      JSON.stringify(connect[0][1].Properties?.AuthorizerId ?? {}).includes(
        authorizerId,
      ),
      '$connect AuthorizerId must ref the REQUEST authorizer',
    );
    for (const routeKey of ['$disconnect', '$default']) {
      const route = routes.filter(
        ([, r]) => r.Properties?.RouteKey === routeKey,
      );
      assert.equal(route.length, 1, `exactly one ${routeKey} route`);
      assert.equal(
        'AuthorizerId' in (route[0][1].Properties ?? {}),
        false,
        `${routeKey} must not set an AuthorizerId property`,
      );
    }
  });

  it('renders a token-safe access-log format on a ONE_WEEK log group', () => {
    const [, stage] = onlyResource(wsTemplate, 'AWS::ApiGatewayV2::Stage');
    const format = String(
      stage.Properties?.AccessLogSettings?.Format ?? '',
    );
    assert.ok(format.length > 0, 'stage must set an access-log format');
    assert.ok(
      format.includes('$context.requestId'),
      'access-log format must include $context.requestId',
    );
    assert.equal(
      format.toLowerCase().includes('querystring'),
      false,
      'access-log format must not contain querystring',
    );
    assert.equal(
      format.toLowerCase().includes('header'),
      false,
      'access-log format must not contain header',
    );
    const logGroups = resourcesOfType(wsTemplate, 'AWS::Logs::LogGroup');
    assert.equal(logGroups.length, 1, 'exactly one access log group');
    assert.equal(logGroups[0][1].Properties?.RetentionInDays, 7);
    assert.ok(
      JSON.stringify(stage.Properties?.AccessLogSettings?.DestinationArn ?? {}).includes(
        logGroups[0][0],
      ),
      'access-log destination must ref the created log group',
    );
  });

  it('pins the ws-connections table: pk, GSI, TTL, billing, SSE', () => {
    const [tableId, table] = onlyResource(wsTemplate, 'AWS::DynamoDB::Table');
    const props = table.Properties ?? {};
    assert.equal(props.TableName, 'ws-connections');
    assert.deepEqual(props.KeySchema, [
      { AttributeName: 'connection_id', KeyType: 'HASH' },
    ]);
    const attributeTypes = Object.fromEntries(
      asArray(props.AttributeDefinitions).map((d: any) => [
        d.AttributeName,
        d.AttributeType,
      ]),
    );
    assert.equal(attributeTypes.connection_id, 'S');
    assert.equal(attributeTypes.user_id, 'S');
    assert.equal(props.BillingMode, 'PAY_PER_REQUEST');
    // AWS_MANAGED renders exactly SSEEnabled:true with no SSEType.
    assert.deepEqual(props.SSESpecification, { SSEEnabled: true });
    assert.deepEqual(props.TimeToLiveSpecification, {
      AttributeName: 'expires_at',
      Enabled: true,
    });
    const gsis = asArray(props.GlobalSecondaryIndexes);
    assert.equal(gsis.length, 1, 'exactly one GSI');
    assert.equal((gsis[0] as any).IndexName, 'user_id-index');
    assert.deepEqual((gsis[0] as any).KeySchema, [
      { AttributeName: 'user_id', KeyType: 'HASH' },
      { AttributeName: 'connection_id', KeyType: 'RANGE' },
    ]);
    // Table logical id is referenced by the connect/disconnect env + IAM.
    assert.ok(tableId.length > 0);
    assert.equal(table.DeletionPolicy, 'Retain');
    assert.equal(table.UpdateReplacePolicy, 'Retain');
  });

  it('pins exactly 4 nodejs20.x functions: handlers, 256MB, 10s, x86_64', () => {
    const handlers = resourcesOfType(wsTemplate, 'AWS::Lambda::Function')
      .map(([, fn]) => fn.Properties?.Handler)
      .sort();
    assert.deepEqual(handlers, [
      'authorizer.handler',
      'handlers.connect',
      'handlers.defaultMessage',
      'handlers.disconnect',
    ]);
    for (const [, fn] of resourcesOfType(wsTemplate, 'AWS::Lambda::Function')) {
      const props = fn.Properties ?? {};
      assert.equal(props.Runtime, 'nodejs20.x');
      assert.equal(props.MemorySize, 256);
      assert.equal(props.Timeout, 10);
      assert.deepEqual(props.Architectures, ['x86_64']);
    }
  });

  it('pins exact env sets per function, imported from the right stacks', () => {
    const [tableId] = onlyResource(wsTemplate, 'AWS::DynamoDB::Table');

    const authorizerEnv = envOf('authorizer.handler');
    assert.deepEqual(Object.keys(authorizerEnv).sort(), [
      'COGNITO_USER_POOL_CLIENT_ID',
      'COGNITO_USER_POOL_ID',
    ]);
    assert.ok(
      JSON.stringify(authorizerEnv.COGNITO_USER_POOL_ID).includes(
        'CognitoStack:ExportsOutputRefUserPool',
      ) &&
        !JSON.stringify(authorizerEnv.COGNITO_USER_POOL_ID).includes(
          'UserPoolClient',
        ),
      'COGNITO_USER_POOL_ID must import the user-pool export (not the client)',
    );
    assert.ok(
      JSON.stringify(authorizerEnv.COGNITO_USER_POOL_CLIENT_ID).includes(
        'CognitoStack:ExportsOutputRefUserPoolClient',
      ),
      'COGNITO_USER_POOL_CLIENT_ID must import the user-pool-client export',
    );

    for (const handler of ['handlers.connect', 'handlers.disconnect']) {
      const env = envOf(handler);
      assert.deepEqual(Object.keys(env).sort(), [
        'DYNAMODB_WS_CONNECTIONS_TABLE',
      ]);
      assert.ok(
        JSON.stringify(env.DYNAMODB_WS_CONNECTIONS_TABLE).includes(tableId),
        `${handler} table env must ref the in-stack table`,
      );
    }

    const [, defaultFn] = functionByHandler('handlers.defaultMessage');
    const defaultEnv = defaultFn.Properties?.Environment?.Variables ?? {};
    assert.deepEqual(
      Object.keys(defaultEnv),
      [],
      'default function must have no env vars',
    );
  });

  it('sets no reserved Lambda env keys on any function', () => {
    for (const [id, fn] of resourcesOfType(
      wsTemplate,
      'AWS::Lambda::Function',
    )) {
      const variables = fn.Properties?.Environment?.Variables ?? {};
      for (const key of Object.keys(variables)) {
        assert.equal(
          RESERVED_LAMBDA_ENV_KEYS.has(key),
          false,
          `${id} must not set reserved Lambda env key ${key}`,
        );
      }
    }
  });

  it('grants exactly one PutItem and one DeleteItem in the WS stack, nothing broader', () => {
    const [tableId] = onlyResource(wsTemplate, 'AWS::DynamoDB::Table');
    const statements = policyStatements(wsTemplate);
    const withAction = (action: string) =>
      statements.filter((s) => asArray(s.Action).includes(action));

    const put = withAction('dynamodb:PutItem');
    assert.equal(put.length, 1, 'exactly one PutItem statement');
    assert.deepEqual(asArray(put[0].Action), ['dynamodb:PutItem']);
    assert.deepEqual(put[0].Resource, { 'Fn::GetAtt': [tableId, 'Arn'] });

    const del = withAction('dynamodb:DeleteItem');
    assert.equal(del.length, 1, 'exactly one DeleteItem statement');
    assert.deepEqual(asArray(del[0].Action), ['dynamodb:DeleteItem']);
    assert.deepEqual(del[0].Resource, { 'Fn::GetAtt': [tableId, 'Arn'] });

    for (const statement of statements) {
      for (const action of asArray(statement.Action)) {
        assert.notEqual(action, '*', 'no wildcard actions in WS stack');
        assert.notEqual(
          action,
          'dynamodb:*',
          'no dynamodb:* actions in WS stack',
        );
        assert.equal(
          typeof action === 'string' && action.startsWith('execute-api:'),
          false,
          'no execute-api statements in WS stack (worker grant lives on KmsStack role)',
        );
      }
    }
    assert.equal(
      statements.length,
      2,
      'only connect/disconnect policies exist in the WS template',
    );
  });

  it('grants exactly one scoped ManageConnections statement on the KmsStack role', () => {
    const statements = policyStatements(kmsTemplate).filter((s) =>
      asArray(s.Action).includes('execute-api:ManageConnections'),
    );
    assert.equal(
      statements.length,
      1,
      'exactly one ManageConnections statement in KmsStack template',
    );
    const [statement] = statements;
    assert.deepEqual(asArray(statement.Action), [
      'execute-api:ManageConnections',
    ]);
    const resourceJson = JSON.stringify(statement.Resource ?? {});
    assert.ok(
      resourceJson.includes('/prod/POST/@connections/*'),
      `ManageConnections resource must contain /prod/POST/@connections/*, got ${resourceJson}`,
    );
    assert.ok(
      resourceJson.includes('BuyerWsStack:ExportsOutputRefWsApi'),
      'ManageConnections resource must import the WsApi id from BuyerWsStack',
    );
    assert.equal(asArray(statement.Resource).length, 1);
    assert.equal(resourceJson.split('*').length - 1, 1);
    for (const resource of asArray(statement.Resource)) {
      assert.notEqual(resource, '*', 'no bare * ManageConnections resource');
    }
    assert.equal(
      JSON.stringify(kmsTemplate).includes('execute-api:*'),
      false,
      'KmsStack must not grant execute-api:*',
    );
  });

  it('contains zero ELB/ECS/EC2/CloudFront/VpcLink types', () => {
    for (const [id, resource] of Object.entries(wsTemplate.Resources ?? {})) {
      for (const prefix of FORBIDDEN_PREFIXES) {
        assert.equal(
          resource.Type.startsWith(prefix),
          false,
          `${id} must not contain ${resource.Type}`,
        );
      }
      assert.notEqual(
        resource.Type,
        'AWS::ApiGatewayV2::VpcLink',
        `${id} must not contain a VpcLink`,
      );
    }
  });

  it('exposes the BuyerWsUrl output with an intrinsic value', () => {
    const value = (
      wsTemplate.Outputs?.BuyerWsUrl as Record<string, any> | undefined
    )?.Value;
    assert.equal(typeof value, 'object', 'BuyerWsUrl must be intrinsic');
    assert.notEqual(value, null);
    assert.ok(
      JSON.stringify(value).includes('/prod'),
      'BuyerWsUrl must end at the prod stage',
    );
  });
});
