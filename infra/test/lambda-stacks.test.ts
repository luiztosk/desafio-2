import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { App } from 'aws-cdk-lib';
import { Template } from 'aws-cdk-lib/assertions';
import { SecretsManagerStack } from '../src/stacks/secrets';
import { CognitoStack } from '../src/stacks/cognito';
import { KmsStack } from '../src/stacks/kms';
import { SellerApiStack } from '../src/stacks/seller-api';
import { BuyerApiStack } from '../src/stacks/buyer-api';
import { SellerLambdaStack } from '../src/stacks/seller-lambda';
import { BuyerLambdaStack } from '../src/stacks/buyer-lambda';
import { BuyerWsStack } from '../src/stacks/buyer-ws';

// Lambda + HTTP API hosting variant (Plan 52 D7). One App wired as the
// gated main.ts wires it: foundations with allowLambdaSign: true, the
// two Fargate stacks (env parity + the inherited ledger grant), then
// the two Lambda stacks. Stack modules only — never main.ts. WebStack
// is not needed here.

const app = new App();
const secretsStack = new SecretsManagerStack(app, 'SecretsManagerStack');
const cognitoStack = new CognitoStack(app, 'CognitoStack');
const kmsStack = new KmsStack(app, 'KmsStack', { allowLambdaSign: true });
const sellerApiStack = new SellerApiStack(app, 'SellerApiStack', {
  sellerAddressSecret: secretsStack.sellerAddressSecret,
  cdpCredentialsSecret: secretsStack.cdpCredentialsSecret,
});
const buyerApiStack = new BuyerApiStack(app, 'BuyerApiStack', {
  cognitoStack,
  kmsStack,
  sellerAddressSecret: secretsStack.sellerAddressSecret,
  sellerApiUrl: sellerApiStack.apiUrl,
});
const sellerLambdaStack = new SellerLambdaStack(app, 'SellerLambdaStack', {
  sellerAddressSecret: secretsStack.sellerAddressSecret,
  cdpCredentialsSecret: secretsStack.cdpCredentialsSecret,
});
const buyerWsStack = new BuyerWsStack(app, 'BuyerWsStack', {
  cognitoStack,
  kmsStack,
});
const buyerLambdaStack = new BuyerLambdaStack(app, 'BuyerLambdaStack', {
  cognitoStack,
  kmsStack,
  wsStack: buyerWsStack,
  sellerAddressSecret: secretsStack.sellerAddressSecret,
  sellerApiUrl: sellerLambdaStack.apiUrl,
});

// Default-mode KmsStack (no allowLambdaSign): the flag-OFF template
// must carry no lambda principal. Plan 63 §17: the buyer-payment role's
// SQS statements are unconditional (both queue ARNs in both modes), so
// only the trust principal differs across the flag — no byte-identical
// KmsStack claim survives §17.
const defaultApp = new App();
const defaultKmsStack = new KmsStack(defaultApp, 'KmsStack');

const templates = {
  kms: Template.fromStack(kmsStack).toJSON() as TemplateJson,
  sellerFargate: Template.fromStack(sellerApiStack).toJSON() as TemplateJson,
  buyerFargate: Template.fromStack(buyerApiStack).toJSON() as TemplateJson,
  sellerLambda: Template.fromStack(sellerLambdaStack).toJSON() as TemplateJson,
  buyerLambda: Template.fromStack(buyerLambdaStack).toJSON() as TemplateJson,
  buyerWs: Template.fromStack(buyerWsStack).toJSON() as TemplateJson,
  defaultKms: Template.fromStack(defaultKmsStack).toJSON() as TemplateJson,
};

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

// Functions are distinguished by ImageConfig.Command (Plan 63 S2:
// BuyerLambdaStack now has API app.handler + worker app.worker_handler).
function lambdaFunctionByCommand(
  template: TemplateJson,
  command: string,
): [string, ResourceJson] {
  const found = resourcesOfType(template, 'AWS::Lambda::Function').filter(
    ([, fn]) =>
      JSON.stringify(fn.Properties?.ImageConfig?.Command ?? []) ===
      JSON.stringify([command]),
  );
  assert.equal(
    found.length,
    1,
    `expected exactly one function with command ${command}`,
  );
  return found[0];
}

function lambdaFunction(template: TemplateJson): [string, ResourceJson] {
  return lambdaFunctionByCommand(template, 'app.handler');
}

function lambdaEnv(template: TemplateJson): Record<string, any> {
  const [, fn] = lambdaFunction(template);
  return fn.Properties?.Environment?.Variables ?? {};
}

// Plan 63 S2 §15: the API function carries exactly this 9-key env set
// (CHAT_TASK_QUEUE_URL included; AWS_REGION excluded). Plan 67 §16:
// the worker adds exactly the two WS keys on top of this set.
const EXPECTED_BUYER_LAMBDA_ENV_KEYS = [
  'CHAT_TASK_QUEUE_URL',
  'COGNITO_USER_POOL_CLIENT_ID',
  'COGNITO_USER_POOL_ID',
  'DYNAMODB_TASK_LEDGER_TABLE',
  'DYNAMODB_USER_SETTINGS_TABLE',
  'LEDGER_BACKEND',
  'SELLER_ADDRESS_SECRET_ARN',
  'SELLER_API_URL',
  'X402_KMS_KEY_ID',
];

// Plan 67 §16.4 pin 2: the worker Function's exact 11-key env set
// (the 9 API keys plus the two WS keys, sorted).
const EXPECTED_BUYER_WORKER_ENV_KEYS = [
  ...EXPECTED_BUYER_LAMBDA_ENV_KEYS,
  'DYNAMODB_WS_CONNECTIONS_TABLE',
  'WS_API_ENDPOINT',
].sort();

// Plan 67 §16.4 pin 5: exactly two statements scoped to ws-connections
// resources on the shared KmsStack role — Query on [table, exact index]
// and DeleteItem on [table] — no wildcards, no other DynamoDB actions.
function assertWsConnectionsGrants(kmsTemplate: TemplateJson, label: string): void {
  const statements: Array<Record<string, any>> = [];
  for (const [, policy] of resourcesOfType(kmsTemplate, 'AWS::IAM::Policy')) {
    for (const s of asArray(
      policy.Properties?.PolicyDocument?.Statement,
    ) as Array<Record<string, any>>) {
      statements.push(s);
    }
  }
  const wsStatements = statements.filter((s) =>
    JSON.stringify(s.Resource ?? {}).includes('ws-connections'),
  );
  assert.equal(
    wsStatements.length,
    2,
    `${label}: exactly 2 ws-connections statements, got ${JSON.stringify(wsStatements)}`,
  );
  const actionSet = new Set<string>();
  for (const s of wsStatements) {
    const actions = asArray(s.Action).map(String);
    assert.equal(actions.length, 1, `${label}: each ws statement carries exactly one action, got ${actions}`);
    for (const action of actions) {
      actionSet.add(action);
      assert.equal(
        ['dynamodb:PutItem', 'dynamodb:GetItem', 'dynamodb:Scan', 'dynamodb:UpdateItem'].includes(action),
        false,
        `${label}: no Put/Get/Scan/UpdateItem on ws-connections, got ${action}`,
      );
    }
    const resourceJson = JSON.stringify(s.Resource ?? {});
    assert.equal(resourceJson.includes('*'), false, `${label}: no wildcard in ws-connections resources, got ${resourceJson}`);
    assert.equal(resourceJson.includes('ws-connections/*'), false, `${label}: no ws-connections/* wildcard, got ${resourceJson}`);
    assert.equal(resourceJson.includes('"*"'), false, `${label}: no bare wildcard resource, got ${resourceJson}`);
  }
  assert.deepEqual(
    [...actionSet].sort(),
    ['dynamodb:DeleteItem', 'dynamodb:Query'],
    `${label}: action set on ws-connections resources must be exactly {Query, DeleteItem}`,
  );
  const query = wsStatements.find((s) => asArray(s.Action).includes('dynamodb:Query'));
  assert.ok(query, `${label}: dynamodb:Query statement on ws-connections must exist`);
  const queryResources = asArray(query.Resource);
  assert.equal(queryResources.length, 2, `${label}: Query must carry exactly [table ARN, index ARN], got ${JSON.stringify(queryResources)}`);
  const queryTexts = queryResources.map((r) => JSON.stringify(r));
  const indexTexts = queryTexts.filter((t) => t.includes(':table/ws-connections/index/user_id-index'));
  assert.equal(indexTexts.length, 1, `${label}: Query must carry exactly one exact .../index/user_id-index ARN, got ${queryTexts}`);
  const plainTexts = queryTexts.filter((t) => !t.includes('/index/'));
  assert.equal(plainTexts.length, 1, `${label}: Query must carry exactly one plain table ARN, got ${queryTexts}`);
  assert.ok(plainTexts[0].includes(':table/ws-connections'), `${label}: Query table ARN must scope to ws-connections, got ${plainTexts[0]}`);
  const del = wsStatements.find((s) => asArray(s.Action).includes('dynamodb:DeleteItem'));
  assert.ok(del, `${label}: dynamodb:DeleteItem statement on ws-connections must exist`);
  const delResources = asArray(del.Resource);
  assert.equal(delResources.length, 1, `${label}: DeleteItem must carry exactly [table ARN], got ${JSON.stringify(delResources)}`);
  const delText = JSON.stringify(delResources[0]);
  assert.ok(delText.includes(':table/ws-connections'), `${label}: DeleteItem resource must scope to ws-connections, got ${delText}`);
  assert.equal(delText.includes('/index/'), false, `${label}: DeleteItem must carry no index resource, got ${delText}`);
}

// Reserved Lambda env keys (AWS docs "Defined runtime environment
// variables" + legacy AWS_SECURITY_TOKEN): CreateFunction rejects any
// reserved key set in the template — the 2026-12-13 live CREATE_FAILED
// on both Lambda stacks (AWS_REGION rendered by a Cfn property
// override). The runtime injects these itself; none may be templated.
// PATH/LD_LIBRARY_PATH/PYTHONPATH/AWS_XRAY_* are documented unreserved.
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

function assertNoReservedLambdaEnvKeys(
  template: TemplateJson,
  stack: string,
): void {
  const functions = resourcesOfType(template, 'AWS::Lambda::Function');
  assert.ok(
    functions.length >= 1,
    `${stack} must contain at least one AWS::Lambda::Function`,
  );
  for (const [id, fn] of functions) {
    const variables = fn.Properties?.Environment?.Variables ?? {};
    for (const key of Object.keys(variables)) {
      assert.equal(
        RESERVED_LAMBDA_ENV_KEYS.has(key),
        false,
        `${stack} ${id} must not set reserved Lambda env key ${key} (CreateFunction rejects it; the runtime injects it)`,
      );
    }
  }
}

// Fargate container env/secrets (parity source, same helpers as
// app-stacks.test.ts).
function fargateContainer(template: TemplateJson): Record<string, any> {
  const [, taskDef] = onlyResource(template, 'AWS::ECS::TaskDefinition');
  const containers = taskDef.Properties?.ContainerDefinitions ?? [];
  assert.equal(containers.length, 1, 'expected exactly one container');
  return containers[0];
}

function fargateEnv(container: Record<string, any>): Record<string, any> {
  const env: Record<string, any> = {};
  for (const entry of container.Environment ?? []) {
    env[entry.Name] = entry.Value;
  }
  return env;
}

function fargateSecrets(container: Record<string, any>): Record<string, any> {
  const secrets: Record<string, any> = {};
  for (const entry of container.Secrets ?? []) {
    secrets[entry.Name] = entry.ValueFrom;
  }
  return secrets;
}

// Plan 63 §17: logical id of the queue with the pinned QueueName.
function queueLogicalId(template: TemplateJson, queueName: string): string {
  const found = resourcesOfType(template, 'AWS::SQS::Queue').filter(
    ([, r]) => r.Properties?.QueueName === queueName,
  );
  assert.equal(
    found.length,
    1,
    `expected exactly one queue named ${queueName}`,
  );
  return found[0][0];
}

// Plan 63 §17: a same-stack queue reference (Ref/GetAtt to the own-stack
// queue logical id) — never an Fn::ImportValue from another stack.
function assertSameStackQueueRef(
  valueJson: string,
  logicalId: string,
  label: string,
): void {
  assert.ok(
    valueJson.includes(logicalId),
    `${label} must ref the own-stack queue logical id ${logicalId}, got ${valueJson}`,
  );
  assert.equal(
    valueJson.includes('Fn::ImportValue'),
    false,
    `${label} must be a same-stack intrinsic, not an import, got ${valueJson}`,
  );
  assert.equal(
    valueJson.includes('BuyerApiStack'),
    false,
    `${label} must not reference BuyerApiStack, got ${valueJson}`,
  );
  assert.equal(
    valueJson.includes('SellerApiStack'),
    false,
    `${label} must not reference SellerApiStack, got ${valueJson}`,
  );
}

// Plan 63 §17: pin one stack's FIFO queue pair (attrs + redrive 3 to the
// DLQ logical id). RedrivePolicy renders as a JSON string or an Fn::Join
// intrinsic depending on CDK version paths; normalize to text either way.
function assertChatTaskQueuePair(
  template: TemplateJson,
  mainName: string,
  dlqName: string,
  stackLabel: string,
): void {
  const queues = resourcesOfType(template, 'AWS::SQS::Queue');
  assert.equal(
    queues.length,
    2,
    `${stackLabel} must own exactly 2 queues`,
  );
  const dlqEntry = queues.find(
    ([, r]) => r.Properties?.QueueName === dlqName,
  );
  const mainEntry = queues.find(
    ([, r]) => r.Properties?.QueueName === mainName,
  );
  assert.ok(dlqEntry, `${stackLabel} DLQ ${dlqName} must exist`);
  assert.ok(mainEntry, `${stackLabel} main queue ${mainName} must exist`);
  const [dlqId, dlq] = dlqEntry;
  const [, main] = mainEntry;
  for (const [label, queue] of [
    ['main', main],
    ['dlq', dlq],
  ] as Array<[string, ResourceJson]>) {
    assert.equal(queue.Properties?.FifoQueue, true, `${label} FifoQueue`);
    assert.equal(
      queue.Properties?.VisibilityTimeout,
      660,
      `${label} VisibilityTimeout`,
    );
    assert.equal(
      queue.Properties?.MessageRetentionPeriod,
      1209600,
      `${label} MessageRetentionPeriod`,
    );
  }
  assert.notEqual(
    main.Properties?.ContentBasedDeduplication,
    true,
    'main ContentBasedDeduplication must not be true (dedup id is task_id, app-side)',
  );
  const redriveRaw = main.Properties?.RedrivePolicy;
  let redriveText: string;
  const joinParts = (redriveRaw as Record<string, any> | undefined)?.[
    'Fn::Join'
  ]?.[1];
  if (typeof redriveRaw === 'string') {
    redriveText = redriveRaw;
  } else if (Array.isArray(joinParts)) {
    redriveText = joinParts
      .map((part: unknown) =>
        typeof part === 'string' ? part : JSON.stringify(part),
      )
      .join('');
  } else {
    redriveText = JSON.stringify(redriveRaw ?? {});
  }
  assert.ok(
    redriveText.includes(dlqId),
    `redrive deadLetterTargetArn must ref the DLQ logical id ${dlqId}, got ${redriveText}`,
  );
  assert.ok(
    redriveText.includes('"maxReceiveCount":"3"') ||
      redriveText.includes('"maxReceiveCount":3'),
    `redrive maxReceiveCount must be 3, got ${redriveText}`,
  );
}

// D7.1: every route must target a payload-2.0 AWS_PROXY integration
// whose URI references the stack's Lambda function.
function assertLambdaRoutes(template: TemplateJson, stack: string): void {
  const [fnId] = lambdaFunction(template);
  const integrations = resourcesOfType(
    template,
    'AWS::ApiGatewayV2::Integration',
  );
  for (const [intId, integration] of integrations) {
    assert.equal(
      integration.Properties?.IntegrationType,
      'AWS_PROXY',
      `${stack} ${intId} must be AWS_PROXY`,
    );
    assert.equal(
      integration.Properties?.PayloadFormatVersion,
      '2.0',
      `${stack} ${intId} must pin payload format 2.0`,
    );
    assert.ok(
      JSON.stringify(integration.Properties?.IntegrationUri ?? {}).includes(
        fnId,
      ),
      `${stack} ${intId} IntegrationUri must reference the Lambda function`,
    );
  }
  for (const [, route] of resourcesOfType(
    template,
    'AWS::ApiGatewayV2::Route',
  )) {
    const targetJson = JSON.stringify(route.Properties?.Target ?? {});
    assert.ok(
      integrations.some(([intId]) => targetJson.includes(intId)),
      `${stack} route ${route.Properties?.RouteKey} must target a Lambda integration`,
    );
  }
}

// D7.3: pinned function shape (Plan 63 S2: command/timeout parameterized
// so the worker shape can share this helper with the API/seller shapes).
function assertFunctionShape(
  template: TemplateJson,
  command: string,
  memory: number,
  timeout: number,
  stack: string,
): void {
  const [, fn] = lambdaFunctionByCommand(template, command);
  const props = fn.Properties ?? {};
  assert.equal(props.PackageType, 'Image', `${stack} must be image-packaged`);
  const imageUriJson = JSON.stringify(props.Code?.ImageUri ?? {});
  assert.ok(
    imageUriJson.includes('container-assets') &&
      /[0-9a-f]{64}/.test(imageUriJson),
    `${stack} ImageUri must be the container-assets Fn::Sub (hash tag), got ${imageUriJson}`,
  );
  assert.deepEqual(
    props.ImageConfig?.Command,
    [command],
    `${stack} ImageConfig.Command must be the ${command} override`,
  );
  assert.equal(props.MemorySize, memory, `${stack} memory`);
  assert.equal(props.Timeout, timeout, `${stack} timeout`);
  assert.deepEqual(props.Architectures, ['x86_64'], `${stack} architecture`);
}

const FORBIDDEN_PREFIXES = [
  'AWS::ElasticLoadBalancingV2::',
  'AWS::ECS::',
  'AWS::EC2::',
  'AWS::CloudFront::',
];

function assertZeroForbiddenTypes(template: TemplateJson, stack: string): void {
  for (const [id, resource] of Object.entries(template.Resources ?? {})) {
    for (const prefix of FORBIDDEN_PREFIXES) {
      assert.equal(
        resource.Type.startsWith(prefix),
        false,
        `${stack} ${id} must not contain ${resource.Type} (SCP point)`,
      );
    }
    assert.notEqual(
      resource.Type,
      'AWS::ApiGatewayV2::VpcLink',
      `${stack} ${id} must not contain a VpcLink`,
    );
    assert.notEqual(
      resource.Type,
      'AWS::DynamoDB::Table',
      `${stack} ${id} must not create a table resource`,
    );
  }
}

// Buyer CORS preflight (live preflight fix): the deployed buyer HTTP
// APIs returned no Access-Control-Allow-Origin on OPTIONS, so the web
// origins must be pinned exactly (no wildcard). AllowMethods mirrors
// the browser routes (GET /admin/traces, POST /chat, PUT /settings,
// POST /admin/invites, PATCH /sessions/{session_id} star toggle) plus
// OPTIONS itself. ExposeHeaders stays empty:
// the web code reads no response headers.
const EXPECTED_BUYER_CORS_CONFIGURATION = {
  AllowHeaders: ['Authorization', 'Content-Type'],
  AllowMethods: ['GET', 'POST', 'PUT', 'PATCH', 'OPTIONS'],
  AllowOrigins: [
    'https://desafio2-web-826373215570.s3.amazonaws.com',
  ],
  ExposeHeaders: [],
  MaxAge: 300,
};

function assertBuyerCorsConfiguration(
  template: TemplateJson,
  stack: string,
): void {
  const [, api] = onlyResource(template, 'AWS::ApiGatewayV2::Api');
  const cors = api.Properties?.CorsConfiguration;
  assert.deepEqual(
    cors,
    EXPECTED_BUYER_CORS_CONFIGURATION,
    `${stack} CorsConfiguration must match the pinned buyer preflight exactly`,
  );
  assert.equal(
    JSON.stringify(cors).includes('*'),
    false,
    `${stack} CorsConfiguration must contain no wildcard`,
  );
  assert.deepEqual(
    cors?.ExposeHeaders ?? [],
    [],
    `${stack} CorsConfiguration must expose no headers`,
  );
}

describe('seller lambda stack (Plan 52 D1/D6/D7)', () => {
  const template = templates.sellerLambda;

  it('has exactly 1 function, 1 API, 5 routes, 0 authorizers', () => {
    assert.equal(countOfType(template, 'AWS::Lambda::Function'), 1);
    assert.equal(countOfType(template, 'AWS::ApiGatewayV2::Api'), 1);
    assert.equal(countOfType(template, 'AWS::ApiGatewayV2::Authorizer'), 0);
    const routeKeys = resourcesOfType(template, 'AWS::ApiGatewayV2::Route')
      .map(([, r]) => r.Properties?.RouteKey)
      .sort();
    assert.deepEqual(routeKeys, [
      'GET /agregador/cupons',
      'GET /catalog/products/{product_id}',
      'GET /offers',
      'POST /entregas/cotacoes',
      'POST /loja/cupons/aplicaveis',
    ]);
    assertLambdaRoutes(template, 'SellerLambdaStack');
  });

  it('registers the catalog product route without an authorizer, targeting the sole integration', () => {
    const [integrationId] = onlyResource(
      template,
      'AWS::ApiGatewayV2::Integration',
    );
    const catalogRoutes = resourcesOfType(
      template,
      'AWS::ApiGatewayV2::Route',
    ).filter(
      ([, r]) => r.Properties?.RouteKey === 'GET /catalog/products/{product_id}',
    );
    assert.equal(
      catalogRoutes.length,
      1,
      'exactly one catalog product route must exist',
    );
    const [catalogRouteId, catalogRoute] = catalogRoutes[0];
    assert.equal(
      'AuthorizerId' in (catalogRoute.Properties ?? {}),
      false,
      `${catalogRouteId} must not set an AuthorizerId property`,
    );
    assert.ok(
      JSON.stringify(catalogRoute.Properties?.Target ?? {}).includes(
        integrationId,
      ),
      `${catalogRouteId} Target must reference the sole integration ${integrationId}`,
    );
  });

  it('contains zero ELB/ECS/EC2/CloudFront/VpcLink/table types (SCP point)', () => {
    assertZeroForbiddenTypes(template, 'SellerLambdaStack');
  });

  it('pins the function shape: image, CMD app.handler, 512MB, 29s, x86_64', () => {
    assertFunctionShape(template, 'app.handler', 512, 29, 'SellerLambdaStack');
  });

  it('pins the exact 5-key env set with Fargate-identical literals and plumbing exports', () => {
    const env = lambdaEnv(template);
    assert.deepEqual(Object.keys(env).sort(), [
      'CDP_CREDENTIALS_SECRET_ARN',
      'DYNAMODB_COUPONS_TABLE',
      'DYNAMODB_PRODUCT_CATALOG_TABLE',
      'SELLER_ADDRESS_SECRET_ARN',
      'SELLER_CATALOG_BACKEND',
    ]);
    // Literal parity vs the Fargate seller container in the same App.
    const fargate = fargateEnv(fargateContainer(templates.sellerFargate));
    for (const literal of [
      'SELLER_CATALOG_BACKEND',
      'DYNAMODB_PRODUCT_CATALOG_TABLE',
      'DYNAMODB_COUPONS_TABLE',
    ]) {
      assert.equal(env[literal], fargate[literal], `${literal} must match Fargate`);
    }
    assert.equal(env.SELLER_CATALOG_BACKEND, 'dynamo');
    // Plumbing envs import the same secret exports the Fargate
    // valueFroms do (D7.4/D7.5) — a wrong-secret mutant must fail.
    assert.ok(
      JSON.stringify(env.SELLER_ADDRESS_SECRET_ARN).includes(
        'SecretsManagerStack:ExportsOutputRefSellerAddress',
      ),
      `SELLER_ADDRESS_SECRET_ARN must import the seller-address secret export, got ${JSON.stringify(env.SELLER_ADDRESS_SECRET_ARN)}`,
    );
    assert.ok(
      JSON.stringify(env.CDP_CREDENTIALS_SECRET_ARN).includes(
        'SecretsManagerStack:ExportsOutputRefCdpCredentials',
      ),
      `CDP_CREDENTIALS_SECRET_ARN must import the cdp-credentials secret export, got ${JSON.stringify(env.CDP_CREDENTIALS_SECRET_ARN)}`,
    );
    // App-read secret names are never plain Lambda env (D4).
    for (const appRead of [
      'SELLER_ADDRESS',
      'CDP_API_KEY_ID',
      'CDP_API_KEY_SECRET',
    ]) {
      assert.equal(appRead in env, false, `${appRead} must be loader-injected, not env`);
    }
  });

  it('sets no reserved Lambda env keys on the function (runtime-injected)', () => {
    assertNoReservedLambdaEnvKeys(template, 'SellerLambdaStack');
  });

  it('loader target set equals the Fargate secret key set (secret-source parity)', () => {
    const fargateSecretKeys = Object.keys(
      fargateSecrets(fargateContainer(templates.sellerFargate)),
    ).sort();
    // D4 seller mapping table, pinned here as the loader contract.
    const loaderTargets = [
      'CDP_API_KEY_ID',
      'CDP_API_KEY_SECRET',
      'SELLER_ADDRESS',
    ].sort();
    assert.deepEqual(loaderTargets, fargateSecretKeys);
  });

  it('grants catalog reads + both secret reads on the execution role', () => {
    const policyJson = resourcesOfType(template, 'AWS::IAM::Policy')
      .map(([, r]) => JSON.stringify(r.Properties?.PolicyDocument ?? {}))
      .join('\n');
    for (const needle of [
      'product-catalog',
      'coupons',
      'dynamodb:GetItem',
      'dynamodb:Scan',
      'secretsmanager:GetSecretValue',
      'SecretsManagerStack:ExportsOutputRefSellerAddress',
      'SecretsManagerStack:ExportsOutputRefCdpCredentials',
    ]) {
      assert.ok(policyJson.includes(needle), `seller IAM must contain ${needle}`);
    }
    assert.equal(countOfType(template, 'AWS::DynamoDB::Table'), 0);
  });

  it('exposes the SellerLambdaApiUrl output with an intrinsic value', () => {
    const value = (
      template.Outputs?.SellerLambdaApiUrl as Record<string, any> | undefined
    )?.Value;
    assert.equal(typeof value, 'object', 'SellerLambdaApiUrl must be intrinsic');
    assert.notEqual(value, null);
  });
});

describe('buyer lambda stack (Plan 52 D1/D5/D6/D7)', () => {
  const template = templates.buyerLambda;

  it('has exactly 2 functions, 1 API, 12 routes, 1 authorizer, 1 integration', () => {
    assert.equal(countOfType(template, 'AWS::Lambda::Function'), 2);
    assert.equal(countOfType(template, 'AWS::ApiGatewayV2::Api'), 1);
    assert.equal(countOfType(template, 'AWS::ApiGatewayV2::Authorizer'), 1);
    // Sole integration: a duplicate Lambda integration for a new route
    // must not survive assertLambdaRoutes' per-integration/per-route loops.
    assert.equal(countOfType(template, 'AWS::ApiGatewayV2::Integration'), 1);
    const routeKeys = resourcesOfType(template, 'AWS::ApiGatewayV2::Route')
      .map(([, r]) => r.Properties?.RouteKey)
      .sort();
    assert.deepEqual(routeKeys, [
      'GET /admin/traces',
      'GET /chat/tasks/{task_id}',
      'GET /sessions',
      'GET /sessions/{session_id}',
      'GET /settings',
      'GET /tools',
      'GET /traces',
      'PATCH /sessions/{session_id}',
      'POST /admin/invites',
      'POST /chat',
      'POST /chat/tasks',
      'PUT /settings',
    ]);
    assertLambdaRoutes(template, 'BuyerLambdaStack');
  });

  it('carries the explicit task-ledger grant standalone (Plan 59 §D-D)', () => {
    // Shared-role grants synthesize into the KmsStack role policy (the
    // invites precedent in cognito-invites.test.ts), and in the main
    // harness BuyerApiStack grants the identical statement, so pin the
    // Lambda grant in a standalone App WITHOUT BuyerApiStack: there the
    // task-ledger statement exists only if buyer-lambda.ts grants it.
    const standalone = new App();
    const secrets = new SecretsManagerStack(standalone, 'SecretsManagerStack');
    const pool = new CognitoStack(standalone, 'CognitoStack');
    const kms = new KmsStack(standalone, 'KmsStack', {
      allowLambdaSign: true,
    });
    const seller = new SellerLambdaStack(standalone, 'SellerLambdaStack', {
      sellerAddressSecret: secrets.sellerAddressSecret,
      cdpCredentialsSecret: secrets.cdpCredentialsSecret,
    });
    // Plan 63 §17: BuyerLambdaStack owns its queue pair internally (no
    // chatTaskQueue prop, no throwaway queue stack); ledger-grant
    // isolation still holds (no BuyerApiStack grant can leak in here).
    const ws = new BuyerWsStack(standalone, 'BuyerWsStack', {
      cognitoStack: pool,
      kmsStack: kms,
    });
    new BuyerLambdaStack(standalone, 'BuyerLambdaStack', {
      cognitoStack: pool,
      kmsStack: kms,
      wsStack: ws,
      sellerAddressSecret: secrets.sellerAddressSecret,
      sellerApiUrl: seller.apiUrl,
    });
    const kmsTemplate = Template.fromStack(kms).toJSON() as TemplateJson;
    const policyJson = resourcesOfType(kmsTemplate, 'AWS::IAM::Policy')
      .map(([, r]) => JSON.stringify(r.Properties?.PolicyDocument ?? {}))
      .join('\n');
    for (const needle of [
      'task-ledger',
      'user-settings',
      'dynamodb:PutItem',
      'dynamodb:Scan',
    ]) {
      assert.ok(policyJson.includes(needle), `standalone buyer lambda IAM must contain ${needle}`);
    }
    // Plan 67 §16.4 pin 5 (standalone): BuyerWsStack contributes only
    // ManageConnections here, so the ws-connections statements can only
    // come from buyer-lambda.ts.
    assertWsConnectionsGrants(kmsTemplate, 'standalone');
  });

  it('contains zero ELB/ECS/EC2/CloudFront/VpcLink/table types (SCP point)', () => {
    assertZeroForbiddenTypes(template, 'BuyerLambdaStack');
  });

  it('pins the API function shape: image, CMD app.handler, 1024MB, 29s, x86_64', () => {
    assertFunctionShape(template, 'app.handler', 1024, 29, 'BuyerLambdaStack');
  });

  it('pins the worker function shape: CMD app.worker_handler, 1024MB, 600s, reserved 10, x86_64', () => {
    assertFunctionShape(
      template,
      'app.worker_handler',
      1024,
      600,
      'BuyerLambdaStack worker',
    );
    const [, fn] = lambdaFunctionByCommand(template, 'app.worker_handler');
    assert.equal(
      fn.Properties?.ReservedConcurrentExecutions,
      10,
      'worker ReservedConcurrentExecutions must be 10',
    );
  });

  it('pins the exact 9-key env set; SELLER_API_URL wired to the Lambda seller', () => {
    const env = lambdaEnv(template);
    assert.deepEqual(
      Object.keys(env).sort(),
      EXPECTED_BUYER_LAMBDA_ENV_KEYS,
    );
    // Plan 67 §16.4 pin 1: WS keys are worker-only, explicitly absent here.
    assert.equal('WS_API_ENDPOINT' in env, false, 'API Function must not set WS_API_ENDPOINT');
    assert.equal('DYNAMODB_WS_CONNECTIONS_TABLE' in env, false, 'API Function must not set DYNAMODB_WS_CONNECTIONS_TABLE');
    // Plan 63 §17: queue URL refs this stack's own main queue (same-stack
    // intrinsic, never an import from BuyerApiStack).
    const chatQueueJson = JSON.stringify(env.CHAT_TASK_QUEUE_URL ?? {});
    assertSameStackQueueRef(
      chatQueueJson,
      queueLogicalId(template, 'buyer-chat-tasks.fifo'),
      'CHAT_TASK_QUEUE_URL',
    );
    const fargate = fargateEnv(fargateContainer(templates.buyerFargate));
    for (const literal of [
      'LEDGER_BACKEND',
      'DYNAMODB_TASK_LEDGER_TABLE',
      'DYNAMODB_USER_SETTINGS_TABLE',
    ]) {
      assert.equal(env[literal], fargate[literal], `${literal} must match Fargate`);
    }
    assert.equal(env.LEDGER_BACKEND, 'dynamo');
    assert.equal(env.DYNAMODB_TASK_LEDGER_TABLE, 'task-ledger');
    assert.equal(env.DYNAMODB_USER_SETTINGS_TABLE, 'user-settings');
    assert.ok(
      JSON.stringify(env.X402_KMS_KEY_ID).includes(
        'KmsStack:ExportsOutputRefKey',
      ),
      'X402_KMS_KEY_ID must import the KMS key-id export',
    );
    assert.ok(
      JSON.stringify(env.COGNITO_USER_POOL_ID).includes(
        'CognitoStack:ExportsOutputRefUserPool',
      ) &&
        !JSON.stringify(env.COGNITO_USER_POOL_ID).includes('UserPoolClient'),
      'COGNITO_USER_POOL_ID must import the user-pool export (not the client)',
    );
    assert.ok(
      JSON.stringify(env.COGNITO_USER_POOL_CLIENT_ID).includes(
        'CognitoStack:ExportsOutputRefUserPoolClient',
      ),
      'COGNITO_USER_POOL_CLIENT_ID must import the user-pool-client export',
    );
    // D1: the buyer Lambda talks to the Lambda seller, never the
    // Fargate ALB (a wrong-source mutant must fail both directions).
    const sellerUrlJson = JSON.stringify(env.SELLER_API_URL);
    assert.ok(
      sellerUrlJson.includes('SellerLambdaStack:ExportsOutput'),
      `SELLER_API_URL must import a SellerLambdaStack export, got ${sellerUrlJson}`,
    );
    assert.equal(
      sellerUrlJson.includes('SellerApiStack:'),
      false,
      'SELLER_API_URL must not import any SellerApiStack export',
    );
    assert.ok(
      JSON.stringify(env.SELLER_ADDRESS_SECRET_ARN).includes(
        'SecretsManagerStack:ExportsOutputRefSellerAddress',
      ),
      'SELLER_ADDRESS_SECRET_ARN must import the seller-address secret export',
    );
    assert.equal('SELLER_ADDRESS' in env, false, 'SELLER_ADDRESS must be loader-injected');
    assert.equal('CDP_API_KEY_ID' in env, false);
    assert.equal('CDP_API_KEY_SECRET' in env, false);
  });

  it('pins the worker function env: exact 11-key set (9 API keys + 2 WS keys, Plan 67 §16)', () => {
    const [, workerFn] = lambdaFunctionByCommand(template, 'app.worker_handler');
    const env = workerFn.Properties?.Environment?.Variables ?? {};
    assert.deepEqual(
      Object.keys(env).sort(),
      EXPECTED_BUYER_WORKER_ENV_KEYS,
    );
    const chatQueueJson = JSON.stringify(env.CHAT_TASK_QUEUE_URL ?? {});
    assertSameStackQueueRef(
      chatQueueJson,
      queueLogicalId(template, 'buyer-chat-tasks.fifo'),
      'worker CHAT_TASK_QUEUE_URL',
    );
    assert.equal(env.LEDGER_BACKEND, 'dynamo');
    assert.equal(env.DYNAMODB_TASK_LEDGER_TABLE, 'task-ledger');
    assert.equal(env.DYNAMODB_USER_SETTINGS_TABLE, 'user-settings');
    // §16.4 pin 3 (amended): WS_API_ENDPOINT is exactly the Fn::Join
    // importing the WsApi Ref export — segment-for-segment equal to the
    // BuyerWsUrl output composition modulo ImportValue-vs-Ref on WsApi.
    const join = (env.WS_API_ENDPOINT as Record<string, any>)?.['Fn::Join'];
    assert.ok(Array.isArray(join), `WS_API_ENDPOINT must be an Fn::Join, got ${JSON.stringify(env.WS_API_ENDPOINT)}`);
    assert.equal(join[0], '', 'WS_API_ENDPOINT Fn::Join delimiter must be empty');
    const segments = join[1] as unknown[];
    assert.equal(segments.length, 6, `WS_API_ENDPOINT must have exactly 6 segments, got ${JSON.stringify(segments)}`);
    const importValue = (segments[0] as Record<string, any>)?.['Fn::ImportValue'];
    assert.equal(typeof importValue, 'string', `first segment must be an Fn::ImportValue, got ${JSON.stringify(segments[0])}`);
    assert.ok(
      (importValue as string).includes('BuyerWsStack:ExportsOutputRefWsApi'),
      `WS_API_ENDPOINT must import the WsApi Ref export, got ${importValue}`,
    );
    assert.deepEqual(segments.slice(1), [
      '.execute-api.',
      { Ref: 'AWS::Region' },
      '.',
      { Ref: 'AWS::URLSuffix' },
      '/prod',
    ]);
    const wsUrlOutput = (
      templates.buyerWs.Outputs?.BuyerWsUrl as Record<string, any> | undefined
    )?.Value;
    const outputJoin = (wsUrlOutput as Record<string, any>)?.['Fn::Join'];
    assert.ok(Array.isArray(outputJoin), `BuyerWsUrl output must be an Fn::Join, got ${JSON.stringify(wsUrlOutput)}`);
    assert.equal(outputJoin[0], join[0], 'BuyerWsUrl and WS_API_ENDPOINT Fn::Join delimiters must match');
    const outputSegments = outputJoin[1] as unknown[];
    assert.equal(outputSegments.length, segments.length, 'BuyerWsUrl and WS_API_ENDPOINT segment counts must match');
    assert.deepEqual(
      outputSegments.slice(1),
      segments.slice(1),
      'BuyerWsUrl and WS_API_ENDPOINT must be segment-for-segment equal after the WsApi segment',
    );
    assert.equal(
      typeof (outputSegments[0] as Record<string, any>)?.Ref,
      'string',
      `BuyerWsUrl first segment must Ref the WsApi, got ${JSON.stringify(outputSegments[0])}`,
    );
    // §16.4 pin 4: plain-string literal, never an intrinsic.
    assert.equal(typeof env.DYNAMODB_WS_CONNECTIONS_TABLE, 'string');
    assert.equal(env.DYNAMODB_WS_CONNECTIONS_TABLE, 'ws-connections');
  });

  it('sets no reserved Lambda env keys on the function (runtime-injected)', () => {
    assertNoReservedLambdaEnvKeys(template, 'BuyerLambdaStack');
  });

  it('loader target set equals the Fargate buyer secret key set', () => {
    const fargateSecretKeys = Object.keys(
      fargateSecrets(fargateContainer(templates.buyerFargate)),
    ).sort();
    const loaderTargets = ['SELLER_ADDRESS'];
    assert.deepEqual(loaderTargets, fargateSecretKeys);
  });

  it('mirrors the JWT authorizer hardening on every route', () => {
    const [authorizerId, authorizer] = onlyResource(
      template,
      'AWS::ApiGatewayV2::Authorizer',
    );
    assert.equal(authorizer.Properties?.AuthorizerType, 'JWT');
    const jwt = authorizer.Properties?.JwtConfiguration ?? {};
    assert.equal(typeof jwt.Issuer, 'object', 'issuer must be intrinsic');
    const issuerJson = JSON.stringify(jwt.Issuer);
    assert.ok(
      issuerJson.includes('Fn::ImportValue') &&
        issuerJson.includes('CognitoStack:ExportsOutputRefUserPool') &&
        !issuerJson.includes('UserPoolClient'),
      'issuer must import the Cognito user-pool id export (not a literal, not the client id)',
    );
    assert.ok(
      JSON.stringify(jwt.Audience).includes(
        'CognitoStack:ExportsOutputRefUserPoolClient',
      ),
      'audience must import the Cognito user-pool-client id export by intrinsic',
    );
    assert.ok(
      asArray(authorizer.Properties?.IdentitySource).includes(
        '$request.header.Authorization',
      ),
    );
    for (const [, route] of resourcesOfType(
      template,
      'AWS::ApiGatewayV2::Route',
    )) {
      assert.equal(route.Properties?.AuthorizationType, 'JWT');
      assert.ok(
        JSON.stringify(route.Properties?.AuthorizerId ?? {}).includes(
          authorizerId,
        ),
        'every route AuthorizerId must ref the JWT authorizer',
      );
    }
  });

  it('runs on the reused buyer-payment role imported from KmsStack', () => {
    const [, fn] = lambdaFunction(template);
    assert.ok(
      JSON.stringify(fn.Properties?.Role ?? {}).includes(
        'KmsStack:ExportsOutputFnGetAttBuyerPaymentRole',
      ),
      'Function Role must reference the buyer-payment role export from KmsStack',
    );
  });

  it('exposes the BuyerLambdaApiUrl output with an intrinsic value', () => {
    const value = (
      template.Outputs?.BuyerLambdaApiUrl as Record<string, any> | undefined
    )?.Value;
    assert.equal(typeof value, 'object', 'BuyerLambdaApiUrl must be intrinsic');
    assert.notEqual(value, null);
  });
});

describe('gated kms stack (Plan 52 D5)', () => {
  const template = templates.kms;

  it('trusts both ecs-tasks and lambda principals', () => {
    const [, role] = onlyResource(template, 'AWS::IAM::Role');
    const trustJson = JSON.stringify(
      role.Properties?.AssumeRolePolicyDocument ?? {},
    );
    assert.ok(trustJson.includes('ecs-tasks.amazonaws.com'));
    assert.ok(trustJson.includes('lambda.amazonaws.com'));
  });

  it('carries inherited ledger grant, seller-address read and basic-exec policy', () => {
    const policyJson = resourcesOfType(template, 'AWS::IAM::Policy')
      .map(([, r]) => JSON.stringify(r.Properties?.PolicyDocument ?? {}))
      .join('\n');
    for (const needle of [
      'task-ledger',
      'user-settings',
      'dynamodb:PutItem',
      'dynamodb:GetItem',
      'secretsmanager:GetSecretValue',
      'SecretsManagerStack:ExportsOutputRefSellerAddress',
    ]) {
      assert.ok(policyJson.includes(needle), `gated KmsStack IAM must contain ${needle}`);
    }
    assert.ok(
      JSON.stringify(template).includes('AWSLambdaBasicExecutionRole'),
      'gated KmsStack must attach AWSLambdaBasicExecutionRole to the reused role',
    );
  });

  it('keeps exactly one kms:Sign key-policy statement to the buyer-payment role', () => {
    const [roleId] = onlyResource(template, 'AWS::IAM::Role');
    const [, key] = onlyResource(template, 'AWS::KMS::Key');
    const statements = asArray(
      key.Properties?.KeyPolicy?.Statement,
    ) as Array<Record<string, any>>;
    const signStatements = statements.filter((s) =>
      asArray(s.Action).includes('kms:Sign'),
    );
    assert.equal(signStatements.length, 1);
    const principalJson = JSON.stringify(signStatements[0].Principal ?? {});
    assert.ok(principalJson.includes(roleId));
    assert.equal(principalJson.includes(':root'), false);
    assert.equal(principalJson.includes('*'), false);
  });

  it('grants only streaming Bedrock invoke on the exact foundation-model, account-scoped inference-profile and destination-region foundation-model ARNs', () => {
    const bedrockStatements: Array<Record<string, any>> = [];
    for (const [, policy] of resourcesOfType(template, 'AWS::IAM::Policy')) {
      const statements = asArray(
        policy.Properties?.PolicyDocument?.Statement,
      ) as Array<Record<string, any>>;
      for (const statement of statements) {
        const hasBedrockAction = asArray(statement.Action).some(
          (action) =>
            typeof action === 'string' && action.startsWith('bedrock:'),
        );
        if (hasBedrockAction) {
          bedrockStatements.push(statement);
        }
      }
    }
    assert.equal(
      bedrockStatements.length,
      1,
      'exactly one IAM policy statement must carry a bedrock action',
    );
    const [statement] = bedrockStatements;
    assert.deepEqual(asArray(statement.Action), [
      'bedrock:InvokeModelWithResponseStream',
    ]);
    assert.equal(
      asArray(statement.Resource).length,
      4,
      'Bedrock statement must carry exactly four resources',
    );
    const [
      foundationResource,
      profileResource,
      eastDestinationResource,
      westDestinationResource,
    ] = asArray(statement.Resource);
    const foundationJson = JSON.stringify(foundationResource ?? {});
    const profileJson = JSON.stringify(profileResource ?? {});
    const eastDestinationJson = JSON.stringify(eastDestinationResource ?? {});
    const westDestinationJson = JSON.stringify(westDestinationResource ?? {});
    const resourceJson = JSON.stringify(statement.Resource ?? {});
    assert.ok(
      foundationJson.includes(
        'foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0',
      ),
      `Bedrock foundation resource must be the exact foundation-model ARN, got ${foundationJson}`,
    );
    assert.ok(
      foundationJson.includes(
        '::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0"',
      ),
      `Bedrock foundation resource must have an empty account segment, got ${foundationJson}`,
    );
    assert.ok(
      profileJson.includes(
        ':inference-profile/us.anthropic.claude-haiku-4-5-20251001-v1:0"',
      ),
      `Bedrock profile resource must be the exact account-scoped inference-profile ARN, got ${profileJson}`,
    );
    assert.ok(
      profileJson.includes('"Ref":"AWS::AccountId"'),
      `Bedrock profile resource must carry the AWS::AccountId Ref in its ARN join, got ${profileJson}`,
    );
    assert.ok(
      eastDestinationJson.includes(
        'bedrock:us-east-2::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0"',
      ),
      `Bedrock us-east-2 destination resource must be the exact destination-region foundation-model ARN, got ${eastDestinationJson}`,
    );
    assert.ok(
      westDestinationJson.includes(
        'bedrock:us-west-2::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0"',
      ),
      `Bedrock us-west-2 destination resource must be the exact destination-region foundation-model ARN, got ${westDestinationJson}`,
    );
    assert.ok(
      resourceJson.includes(
        'bedrock:us-east-2::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0',
      ),
      `Bedrock resources must include the us-east-2 destination foundation-model ARN, got ${resourceJson}`,
    );
    assert.ok(
      resourceJson.includes(
        'bedrock:us-west-2::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0',
      ),
      `Bedrock resources must include the us-west-2 destination foundation-model ARN, got ${resourceJson}`,
    );
    assert.equal(
      profileJson.includes(':aws:inference-profile/'),
      false,
      `Bedrock profile resource must not use the system-form aws-account segment, got ${profileJson}`,
    );
    assert.equal(
      resourceJson.includes(':aws:inference-profile/'),
      false,
      `Bedrock resources must not use the system-form aws-account segment, got ${resourceJson}`,
    );
    assert.ok(
      foundationJson.includes(':bedrock:'),
      `Bedrock foundation resource must be on the bedrock service, got ${foundationJson}`,
    );
    assert.ok(
      profileJson.includes(':bedrock:'),
      `Bedrock profile resource must be on the bedrock service, got ${profileJson}`,
    );
    assert.ok(
      resourceJson.includes('bedrock'),
      `Bedrock resource must reference the bedrock service, got ${resourceJson}`,
    );
    assert.equal(
      resourceJson.includes('*'),
      false,
      `Bedrock resource must not be a wildcard, got ${resourceJson}`,
    );
    const wholeJson = JSON.stringify(template);
    assert.equal(
      wholeJson.includes('bedrock:*'),
      false,
      'KmsStack must not grant bedrock:*',
    );
    assert.equal(
      wholeJson.includes('"bedrock:InvokeModel"'),
      false,
      'KmsStack must not grant the non-streaming bedrock:InvokeModel action',
    );
  });
});

describe('default kms stack (Plan 52 D5 flag OFF)', () => {
  it('carries no ws-connections grants (Plan 67 §16.4 pin 7)', () => {
    assert.equal(
      JSON.stringify(templates.defaultKms).includes('ws-connections'),
      false,
      'flag-OFF KmsStack must contain no ws-connections statements',
    );
  });

  it('carries no lambda principal anywhere', () => {
    assert.equal(
      JSON.stringify(templates.defaultKms).includes('lambda.amazonaws.com'),
      false,
    );
  });

  it('still grants the unconditional dual-queue SQS statements (Plan 63 §17)', () => {
    // §17: KmsStack SQS grants are unconditional (both allowLambdaSign
    // modes) — the Fargate path needs its grant even when the Lambda
    // stacks are absent, and a grant on a not-yet-created queue ARN
    // string is harmless. Only the trust principal differs by mode.
    const json = JSON.stringify(templates.defaultKms);
    for (const literal of [
      'buyer-chat-tasks.fifo',
      'buyer-chat-tasks-fargate.fifo',
    ]) {
      assert.ok(
        json.includes(literal),
        `default KmsStack must grant SQS on ${literal}`,
      );
    }
    for (const dlqLiteral of [
      'buyer-chat-tasks-dlq.fifo',
      'buyer-chat-tasks-fargate-dlq.fifo',
    ]) {
      assert.equal(
        json.includes(dlqLiteral),
        false,
        `default KmsStack SQS grants must carry no DLQ ARN (${dlqLiteral})`,
      );
    }
    assert.equal(json.includes('sqs:*'), false, 'default KmsStack: sqs:*');
    assert.equal(
      json.includes('"sqs:SendMessage"'),
      true,
      'default KmsStack must grant sqs:SendMessage unconditionally',
    );
  });
});

describe('buyer CORS preflight (live preflight fix)', () => {
  it('pins the exact CorsConfiguration on the buyer Lambda HttpApi', () => {
    assertBuyerCorsConfiguration(templates.buyerLambda, 'BuyerLambdaStack');
  });

  it('pins the same exact CorsConfiguration on the buyer Fargate HttpApi', () => {
    assertBuyerCorsConfiguration(templates.buyerFargate, 'BuyerApiStack');
  });

  it('gives the seller Lambda HttpApi no CorsConfiguration at all', () => {
    const [, api] = onlyResource(
      templates.sellerLambda,
      'AWS::ApiGatewayV2::Api',
    );
    assert.equal(
      api.Properties?.CorsConfiguration,
      undefined,
      'SellerLambdaStack HttpApi must carry no CorsConfiguration',
    );
    assert.equal(
      'CorsConfiguration' in (api.Properties ?? {}),
      false,
      'SellerLambdaStack HttpApi must not set a CorsConfiguration property',
    );
  });

  it('keeps the seller Fargate stack ALB-only with zero HttpApi resources', () => {
    assert.equal(
      countOfType(templates.sellerFargate, 'AWS::ApiGatewayV2::Api'),
      0,
      'SellerApiStack must contain zero AWS::ApiGatewayV2::Api resources',
    );
    assert.deepEqual(
      resourcesOfType(templates.sellerFargate, 'AWS::ApiGatewayV2::Api'),
      [],
    );
  });

  it('forwards every path at the seller Fargate listener: 0 ListenerRules, 1 Listener default-forwarding to the sole TargetGroup', () => {
    assert.equal(
      countOfType(
        templates.sellerFargate,
        'AWS::ElasticLoadBalancingV2::ListenerRule',
      ),
      0,
      'SellerApiStack must contain zero AWS::ElasticLoadBalancingV2::ListenerRule resources',
    );
    const [targetGroupId] = onlyResource(
      templates.sellerFargate,
      'AWS::ElasticLoadBalancingV2::TargetGroup',
    );
    const [, listener] = onlyResource(
      templates.sellerFargate,
      'AWS::ElasticLoadBalancingV2::Listener',
    );
    const defaultActions = asArray(
      listener.Properties?.DefaultActions,
    ) as Array<Record<string, any>>;
    assert.equal(
      defaultActions.length,
      1,
      'SellerApiStack listener must have exactly 1 DefaultAction',
    );
    assert.deepEqual(defaultActions[0], {
      TargetGroupArn: { Ref: targetGroupId },
      Type: 'forward',
    });
  });
});

describe('cross-cutting (D7.8)', () => {
  it('no Lambda/KMS template carries secret values, placeholder image or context lookups', () => {
    // Plan 63 S2: buyerLambda is out of the /tasks ban (it legitimately
    // carries /chat/tasks routes, scoped-asserted below); the other
    // templates stay banned.
    const named: Record<string, TemplateJson> = {
      sellerLambda: templates.sellerLambda,
      gatedKms: templates.kms,
      defaultKms: templates.defaultKms,
    };
    for (const [name, template] of Object.entries(named)) {
      const json = JSON.stringify(template);
      assert.equal(json.includes('SecretString'), false, `${name}: SecretString`);
      assert.equal(json.includes('/tasks'), false, `${name}: /tasks`);
      assert.equal(json.includes('amazonlinux'), false, `${name}: amazonlinux`);
      assert.equal(json.includes('vpc-id'), false, `${name}: vpc-id context`);
      assert.equal(
        json.includes('availability-zones'),
        false,
        `${name}: availability-zones context`,
      );
    }
  });

  it('scopes buyerLambda /tasks occurrences to the two chat-task route keys (Plan 63 S2)', () => {
    const taskRouteKeys = resourcesOfType(
      templates.buyerLambda,
      'AWS::ApiGatewayV2::Route',
    )
      .map(([, r]) => r.Properties?.RouteKey)
      .filter((k) => typeof k === 'string' && k.includes('/tasks'))
      .sort();
    assert.deepEqual(taskRouteKeys, [
      'GET /chat/tasks/{task_id}',
      'POST /chat/tasks',
    ]);
  });
});

describe('async chat infra (Plan 63 S2 + §17 queue-move)', () => {
  it('owns FIFO main queue + DLQ in BuyerLambdaStack with pinned attrs and redrive (§17)', () => {
    assertChatTaskQueuePair(
      templates.buyerLambda,
      'buyer-chat-tasks.fifo',
      'buyer-chat-tasks-dlq.fifo',
      'BuyerLambdaStack',
    );
  });

  it('owns the distinct -fargate FIFO pair in BuyerApiStack with pinned attrs and redrive (§17)', () => {
    assertChatTaskQueuePair(
      templates.buyerFargate,
      'buyer-chat-tasks-fargate.fifo',
      'buyer-chat-tasks-fargate-dlq.fifo',
      'BuyerApiStack',
    );
  });

  it('carries zero dependency on SellerApiStack/BuyerApiStack in BuyerLambdaStack (§17)', () => {
    const json = JSON.stringify(templates.buyerLambda);
    const importTargets = [
      ...json.matchAll(/"Fn::ImportValue":"([^"]+)"/g),
    ].map((m) => m[1]);
    assert.ok(
      importTargets.length >= 1,
      'dependency scan must be non-vacuous (imports exist)',
    );
    assert.ok(
      importTargets.some((t) => t.includes('KmsStack:ExportsOutput')),
      `scan must see allowed KmsStack imports, got ${importTargets}`,
    );
    assert.ok(
      importTargets.some((t) => t.includes('CognitoStack:ExportsOutput')),
      `scan must see allowed CognitoStack imports, got ${importTargets}`,
    );
    // Plan 67 §16.4 pin 6: the single BuyerWsStack import (WsApi Ref
    // export for the worker WS_API_ENDPOINT join) is allowlisted.
    assert.ok(
      importTargets.some((t) => t.includes('BuyerWsStack:ExportsOutput')),
      `scan must see the allowed BuyerWsStack import, got ${importTargets}`,
    );
    for (const target of importTargets) {
      assert.equal(
        target.includes('SellerApiStack'),
        false,
        `BuyerLambdaStack must not import SellerApiStack, got ${target}`,
      );
      assert.equal(
        target.includes('BuyerApiStack'),
        false,
        `BuyerLambdaStack must not import BuyerApiStack, got ${target}`,
      );
    }
    assert.equal(
      json.includes('BuyerApiStack:ExportsOutput'),
      false,
      'BuyerLambdaStack must not reference BuyerApiStack exports',
    );
    assert.equal(
      json.includes('SellerApiStack:ExportsOutput'),
      false,
      'BuyerLambdaStack must not reference SellerApiStack exports',
    );
    assert.equal(
      json.includes('BuyerApiStack'),
      false,
      'BuyerLambdaStack template must not mention BuyerApiStack at all',
    );
  });

  it('wires exactly one ESM in BuyerLambdaStack on its own queue (batch 1, window 0, same-stack ARN) and none in BuyerApiStack (§17)', () => {
    const [, esm] = onlyResource(
      templates.buyerLambda,
      'AWS::Lambda::EventSourceMapping',
    );
    assert.equal(esm.Properties?.BatchSize, 1, 'ESM BatchSize');
    assert.equal(
      esm.Properties?.MaximumBatchingWindowInSeconds,
      0,
      'ESM MaximumBatchingWindowInSeconds',
    );
    const arnJson = JSON.stringify(esm.Properties?.EventSourceArn ?? {});
    assertSameStackQueueRef(
      arnJson,
      queueLogicalId(templates.buyerLambda, 'buyer-chat-tasks.fifo'),
      'ESM EventSourceArn',
    );
    assert.equal(
      countOfType(templates.buyerFargate, 'AWS::Lambda::EventSourceMapping'),
      0,
      'BuyerApiStack must carry no ESM',
    );
    assert.equal(
      countOfType(templates.buyerLambda, 'AWS::SQS::Queue'),
      2,
      'BuyerLambdaStack must own exactly its queue pair',
    );
  });

  it('keeps the SCP sweep clean: CloudFront 0 in both buyer templates, ELB 0 in buyerLambda', () => {
    assert.equal(
      countOfType(templates.buyerLambda, 'AWS::CloudFront::Distribution'),
      0,
    );
    assert.equal(
      countOfType(templates.buyerFargate, 'AWS::CloudFront::Distribution'),
      0,
    );
    assert.equal(
      countOfType(
        templates.buyerLambda,
        'AWS::ElasticLoadBalancingV2::LoadBalancer',
      ),
      0,
    );
  });

  it('scopes sqs grants on the shared KmsStack role to BOTH queue ARNs exactly, no wildcards, no DLQ (§17)', () => {
    const statements: Array<Record<string, any>> = [];
    for (const [, policy] of resourcesOfType(
      templates.kms,
      'AWS::IAM::Policy',
    )) {
      for (const s of asArray(
        policy.Properties?.PolicyDocument?.Statement,
      ) as Array<Record<string, any>>) {
        statements.push(s);
      }
    }
    const sqsStatements = statements.filter((s) =>
      asArray(s.Action)
        .map(String)
        .some((a) => a.startsWith('sqs:')),
    );
    assert.equal(
      sqsStatements.length,
      2,
      'exactly two sqs statements (SendMessage + consume set) on the KmsStack role',
    );
    const actions = new Set<string>();
    for (const s of sqsStatements) {
      for (const action of asArray(s.Action).map(String)) {
        assert.equal(
          action.includes('*'),
          false,
          `sqs action must carry no wildcard, got ${action}`,
        );
        actions.add(action);
      }
    }
    assert.deepEqual(
      [...actions].sort(),
      [
        'sqs:ChangeMessageVisibility',
        'sqs:DeleteMessage',
        'sqs:GetQueueAttributes',
        'sqs:GetQueueUrl',
        'sqs:ReceiveMessage',
        'sqs:SendMessage',
      ],
      'sqs action set on the shared role must be exactly SendMessage + the consume set',
    );
    for (const s of sqsStatements) {
      const resourceJson = JSON.stringify(s.Resource ?? {});
      assert.equal(
        asArray(s.Resource).length,
        2,
        `every sqs statement must carry exactly both queue ARNs, got ${resourceJson}`,
      );
      assert.ok(
        resourceJson.includes('buyer-chat-tasks.fifo'),
        `every sqs resource must scope to the Lambda-path queue ARN, got ${resourceJson}`,
      );
      assert.ok(
        resourceJson.includes('buyer-chat-tasks-fargate.fifo'),
        `every sqs resource must scope to the Fargate-path queue ARN, got ${resourceJson}`,
      );
      assert.equal(
        resourceJson.includes('"*"'),
        false,
        `sqs resource must never be a bare wildcard, got ${resourceJson}`,
      );
      for (const dlqLiteral of [
        'buyer-chat-tasks-dlq',
        'buyer-chat-tasks-fargate-dlq',
      ]) {
        assert.equal(
          resourceJson.includes(dlqLiteral),
          false,
          `sqs grants must carry no DLQ ARN (${dlqLiteral}), got ${resourceJson}`,
        );
      }
    }
  });
});

describe('ws worker wiring (Plan 67 §16)', () => {
  it('grants exactly Query + DeleteItem on ws-connections in the main-harness KmsStack (§16.4 pin 5)', () => {
    assertWsConnectionsGrants(templates.kms, 'main harness');
  });
});
