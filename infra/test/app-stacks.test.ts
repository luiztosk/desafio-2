import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { App } from 'aws-cdk-lib';
import { Template } from 'aws-cdk-lib/assertions';
import { SecretsManagerStack } from '../src/stacks/secrets';
import { CognitoStack } from '../src/stacks/cognito';
import { KmsStack } from '../src/stacks/kms';
import { SellerApiStack } from '../src/stacks/seller-api';
import { BuyerApiStack } from '../src/stacks/buyer-api';
import { WebStack } from '../src/stacks/web';

// Production images are built from the repo-root Docker context at
// synth (Plan 45 D1): the container Image is an intrinsic Fn::Sub to
// the bootstrap container-assets repository with a content-hash tag
// (lib 2.279.0 shape — no per-stack ECR repository resource; probed in
// cdk.out + *.assets.json at synth).

// One App wired exactly as main.ts wires the six new stacks. Stack modules
// only are imported here — never main.ts, which would synth to disk.
const app = new App();
const secretsStack = new SecretsManagerStack(app, 'SecretsManagerStack');
const cognitoStack = new CognitoStack(app, 'CognitoStack');
const kmsStack = new KmsStack(app, 'KmsStack');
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
const webStack = new WebStack(app, 'WebStack');

const templates = {
  secrets: Template.fromStack(secretsStack).toJSON() as TemplateJson,
  cognito: Template.fromStack(cognitoStack).toJSON() as TemplateJson,
  kms: Template.fromStack(kmsStack).toJSON() as TemplateJson,
  seller: Template.fromStack(sellerApiStack).toJSON() as TemplateJson,
  buyer: Template.fromStack(buyerApiStack).toJSON() as TemplateJson,
  web: Template.fromStack(webStack).toJSON() as TemplateJson,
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

function containerOf(template: TemplateJson): Record<string, any> {
  const [, taskDef] = onlyResource(template, 'AWS::ECS::TaskDefinition');
  const containers = taskDef.Properties?.ContainerDefinitions ?? [];
  assert.equal(containers.length, 1, 'expected exactly one container');
  return containers[0];
}

function envMap(container: Record<string, any>): Record<string, any> {
  const env: Record<string, any> = {};
  for (const entry of container.Environment ?? []) {
    env[entry.Name] = entry.Value;
  }
  return env;
}

function secretMap(container: Record<string, any>): Record<string, any> {
  const secrets: Record<string, any> = {};
  for (const entry of container.Secrets ?? []) {
    secrets[entry.Name] = entry.ValueFrom;
  }
  return secrets;
}

function asArray(value: unknown): unknown[] {
  if (value === undefined) return [];
  return Array.isArray(value) ? value : [value];
}

describe('seller-api stack (D6.2)', () => {
  const template = templates.seller;

  it('has exactly one of each ECS/ALB resource with the pinned shape', () => {
    assert.equal(countOfType(template, 'AWS::ECS::Cluster'), 1);
    assert.equal(countOfType(template, 'AWS::ECS::TaskDefinition'), 1);
    assert.equal(countOfType(template, 'AWS::ECS::Service'), 1);
    assert.equal(
      countOfType(template, 'AWS::ElasticLoadBalancingV2::LoadBalancer'),
      1,
    );
    assert.equal(
      countOfType(template, 'AWS::ElasticLoadBalancingV2::Listener'),
      1,
    );

    const [, taskDef] = onlyResource(template, 'AWS::ECS::TaskDefinition');
    assert.equal(taskDef.Properties?.Cpu, '256');
    assert.equal(taskDef.Properties?.Memory, '512');
    assert.equal(taskDef.Properties?.NetworkMode, 'awsvpc');

    const [, service] = onlyResource(template, 'AWS::ECS::Service');
    assert.equal(service.Properties?.DesiredCount, 1);
    const netConfig =
      service.Properties?.NetworkConfiguration?.AwsvpcConfiguration;
    assert.equal(netConfig?.AssignPublicIp, 'ENABLED');

    const [, alb] = onlyResource(
      template,
      'AWS::ElasticLoadBalancingV2::LoadBalancer',
    );
    assert.equal(alb.Properties?.Scheme, 'internet-facing');

    const [, listener] = onlyResource(
      template,
      'AWS::ElasticLoadBalancingV2::Listener',
    );
    assert.equal(listener.Properties?.Port, 80);
    assert.equal(listener.Properties?.Protocol, 'HTTP');
  });

  it('pins the asset-built image (Fn::Sub container-assets intrinsic), container name and port', () => {
    const container = containerOf(template);
    assert.equal(container.Name, 'seller-api');
    // Lib 2.279.0 fromAsset publishes to the bootstrap container-assets
    // repo: zero per-stack ECR repositories (probed shape, Plan 45 D1).
    assert.equal(countOfType(template, 'AWS::ECR::Repository'), 0);
    assert.equal(typeof container.Image, 'object', 'Image must be an intrinsic');
    const imageJson = JSON.stringify(container.Image);
    assert.ok(
      imageJson.includes('container-assets') &&
        /[0-9a-f]{64}/.test(imageJson),
      'Image must be the asset Fn::Sub (container-assets repo + hash tag)',
    );
    assert.equal(
      JSON.stringify(template).includes('amazonlinux'),
      false,
      'seller template must not contain the placeholder registry image',
    );
    assert.deepEqual(
      (container.PortMappings ?? []).map((p: any) => p.ContainerPort),
      [8080],
    );
  });

  it('pins the D4 env/secrets tables: CDP fields, dynamo catalog, zero tables, IAM', () => {
    const container = containerOf(template);
    const env = envMap(container);
    assert.deepEqual(Object.keys(env).sort(), [
      'AWS_REGION',
      'DYNAMODB_COUPONS_TABLE',
      'DYNAMODB_PRODUCT_CATALOG_TABLE',
      'SELLER_CATALOG_BACKEND',
    ]);
    assert.equal(env.SELLER_CATALOG_BACKEND, 'dynamo');
    assert.equal(env.DYNAMODB_PRODUCT_CATALOG_TABLE, 'product-catalog');
    assert.equal(env.DYNAMODB_COUPONS_TABLE, 'coupons');
    assert.ok(
      JSON.stringify(env.AWS_REGION).includes('AWS::Region'),
      'AWS_REGION must be the Stack region pseudo-parameter intrinsic',
    );
    assert.equal('SELLER_ADDRESS' in env, false);
    assert.equal('FACILITATOR_URL' in env, false);

    const secrets = secretMap(container);
    assert.deepEqual(Object.keys(secrets).sort(), [
      'CDP_API_KEY_ID',
      'CDP_API_KEY_SECRET',
      'SELLER_ADDRESS',
    ]);
    // Each CDP entry must import the cdp-credentials secret export AND
    // carry its own field name (a field-swap mutant must fail).
    for (const field of ['CDP_API_KEY_ID', 'CDP_API_KEY_SECRET']) {
      const valueFrom = JSON.stringify(secrets[field] ?? {});
      assert.ok(
        valueFrom.includes('CdpCredentials'),
        `${field} must come from the cdp-credentials secret`,
      );
      assert.ok(
        valueFrom.includes(field),
        `${field} valueFrom must carry its own JSON field name`,
      );
    }

    // fromTableName only: no table resources in the seller template.
    assert.equal(countOfType(template, 'AWS::DynamoDB::Table'), 0);
    // Catalog read grants land on the task role (Plan 45 D4).
    const policies = resourcesOfType(template, 'AWS::IAM::Policy').map(
      ([, r]) => JSON.stringify(r.Properties?.PolicyDocument ?? {}),
    );
    const policyJson = policies.join('\n');
    for (const needle of [
      'product-catalog',
      'coupons',
      'dynamodb:GetItem',
      'dynamodb:Scan',
    ]) {
      assert.ok(policyJson.includes(needle), `seller IAM must contain ${needle}`);
    }
    assert.equal('FACILITATOR_URL' in secrets, false);
  });

  it('health-checks the free /offers route with matcher 200', () => {
    const [, targetGroup] = onlyResource(
      template,
      'AWS::ElasticLoadBalancingV2::TargetGroup',
    );
    assert.equal(targetGroup.Properties?.HealthCheckPath, '/offers');
    assert.equal(targetGroup.Properties?.Matcher?.HttpCode, '200');
  });

  it('sources SELLER_ADDRESS from the secrets stack, never as env', () => {
    const container = containerOf(template);
    const secrets = secretMap(container);
    assert.ok('SELLER_ADDRESS' in secrets, 'SELLER_ADDRESS must be a secret');
    assert.equal(typeof secrets.SELLER_ADDRESS, 'object');
    assert.ok(
      JSON.stringify(secrets.SELLER_ADDRESS).includes(
        'SecretsManagerStack:ExportsOutputRefSellerAddress',
      ),
      'secret valueFrom must import the seller-address secret export, not any other secret/literal',
    );

    const env = envMap(container);
    // Plan 45 D4 seller table: dynamo catalog envs only (SELLER_ADDRESS
    // and the CDP pair are secret-only) — exact set kills extra-env mutants.
    assert.equal('SELLER_ADDRESS' in env, false);
    assert.equal('FACILITATOR_URL' in env, false);
    assert.equal('FACILITATOR_URL' in secrets, false);
  });

  it('exposes the SellerApiUrl output', () => {
    assert.ok(template.Outputs?.SellerApiUrl);
  });
});

describe('buyer-api stack (D6.3)', () => {
  const template = templates.buyer;

  it('has exactly one of each compute/API resource', () => {
    assert.equal(countOfType(template, 'AWS::ECS::Cluster'), 1);
    assert.equal(countOfType(template, 'AWS::ECS::TaskDefinition'), 1);
    assert.equal(countOfType(template, 'AWS::ECS::Service'), 1);
    assert.equal(
      countOfType(template, 'AWS::ElasticLoadBalancingV2::LoadBalancer'),
      1,
    );
    assert.equal(countOfType(template, 'AWS::ApiGatewayV2::Api'), 1);
    assert.equal(countOfType(template, 'AWS::ApiGatewayV2::Authorizer'), 1);
    assert.equal(countOfType(template, 'AWS::ApiGatewayV2::Route'), 12);
    // Sole integration: a duplicate ALB integration (even to the same
    // listener, e.g. without the explicit VpcLink) for a new route must
    // not survive the every-route listener loop below.
    assert.equal(countOfType(template, 'AWS::ApiGatewayV2::Integration'), 1);
  });

  it('exposes exactly GET /admin/traces, GET /chat/tasks/{task_id}, GET /sessions, GET /sessions/{session_id}, GET /settings, GET /tools, GET /traces, PATCH /sessions/{session_id}, POST /admin/invites, POST /chat, POST /chat/tasks and PUT /settings (Plan 63 S2 + Plan 69 §D-H + PR #170 GET /tools + PR #175 PATCH star)', () => {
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
    assert.equal(countOfType(template, 'AWS::SQS::Queue'), 2);
    // Plan 63 §17: Fargate queue names are the distinct -fargate literals
    // (the Lambda-path pair lives in BuyerLambdaStack).
    const queueNames = resourcesOfType(template, 'AWS::SQS::Queue')
      .map(([, r]) => r.Properties?.QueueName)
      .sort();
    assert.deepEqual(queueNames, [
      'buyer-chat-tasks-fargate-dlq.fifo',
      'buyer-chat-tasks-fargate.fifo',
    ]);
  });

  it('binds a JWT authorizer to the Cognito issuer with Authorization identity source', () => {
    const [authorizerId, authorizer] = onlyResource(
      template,
      'AWS::ApiGatewayV2::Authorizer',
    );
    assert.equal(authorizer.Properties?.AuthorizerType, 'JWT');
    const jwt = authorizer.Properties?.JwtConfiguration ?? {};
    // CFN property casing (not L2 prop names): Issuer is a Join intrinsic
    // (region pseudo-param + imported pool id); Audience is a list.
    // Hardened: require the pool-id Fn::ImportValue specifically. The
    // generic `|| includes('Ref')` form was vacuous — the Join always
    // contains {Ref: AWS::Region}, so a literal pool-id mutant passed.
    assert.equal(typeof jwt.Issuer, 'object', 'issuer must be intrinsic');
    const issuerJson = JSON.stringify(jwt.Issuer);
    assert.ok(
      issuerJson.includes('Fn::ImportValue') &&
        issuerJson.includes('CognitoStack:ExportsOutputRefUserPool') &&
        !issuerJson.includes('UserPoolClient'),
      'issuer must import the Cognito user-pool id export (not a literal, not the client id)',
    );
    assert.equal(Array.isArray(jwt.Audience), true, 'audience must be a list');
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
    // Every route must actually carry the authorizer (D1: JWT authorizer
    // on POST /chat AND PUT /settings). Removing it from one route only
    // previously survived: the authorizer resource still existed.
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

  it('integrates routes to the ALB listener', () => {
    const [listenerId] = onlyResource(
      template,
      'AWS::ElasticLoadBalancingV2::Listener',
    );
    const integrations = resourcesOfType(
      template,
      'AWS::ApiGatewayV2::Integration',
    );
    const listenerIntegrationIds = integrations
      .filter(([, r]) =>
        JSON.stringify(r.Properties ?? {}).includes(listenerId),
      )
      .map(([id]) => id);
    assert.ok(
      listenerIntegrationIds.length >= 1,
      'an HTTP API integration must target the ALB listener logical id',
    );
    // Hardened: every route's Target must ref a listener-targeting
    // integration. The previous `some(...)` form let one route swap to a
    // non-ALB integration while the other still satisfied the check.
    for (const [, route] of resourcesOfType(
      template,
      'AWS::ApiGatewayV2::Route',
    )) {
      assert.ok(
        listenerIntegrationIds.some((id) =>
          JSON.stringify(route.Properties ?? {}).includes(id),
        ),
        'every route Target must ref an integration targeting the ALB listener',
      );
    }
  });

  it('pins the D4 env table (9 keys incl. COGNITO_*, DYNAMODB_USER_SETTINGS_TABLE and CHAT_TASK_QUEUE_URL), asset image and SELLER_ADDRESS as secret only', () => {
    const container = containerOf(template);
    assert.equal(container.Name, 'buyer-api');
    // Lib 2.279.0 fromAsset publishes to the bootstrap container-assets
    // repo: zero per-stack ECR repositories (probed shape, Plan 45 D1).
    assert.equal(countOfType(template, 'AWS::ECR::Repository'), 0);
    assert.equal(typeof container.Image, 'object', 'Image must be an intrinsic');
    const imageJson = JSON.stringify(container.Image);
    assert.ok(
      imageJson.includes('container-assets') &&
        /[0-9a-f]{64}/.test(imageJson),
      'Image must be the asset Fn::Sub (container-assets repo + hash tag)',
    );
    assert.equal(
      JSON.stringify(template).includes('amazonlinux'),
      false,
      'buyer template must not contain the placeholder registry image',
    );
    assert.deepEqual(
      (container.PortMappings ?? []).map((p: any) => p.ContainerPort),
      [8080],
    );

    const env = envMap(container);
    assert.deepEqual(Object.keys(env).sort(), [
      'AWS_REGION',
      'CHAT_TASK_QUEUE_URL',
      'COGNITO_USER_POOL_CLIENT_ID',
      'COGNITO_USER_POOL_ID',
      'DYNAMODB_TASK_LEDGER_TABLE',
      'DYNAMODB_USER_SETTINGS_TABLE',
      'LEDGER_BACKEND',
      'SELLER_API_URL',
      'X402_KMS_KEY_ID',
    ]);
    // Plan 63 §17: same-stack queue URL intrinsic (Ref/GetAtt to the own
    // -fargate queue logical id, never an Fn::ImportValue).
    assert.equal(
      typeof env.CHAT_TASK_QUEUE_URL,
      'object',
      'CHAT_TASK_QUEUE_URL must be the same-stack queue URL intrinsic',
    );
    const fargateMainQueue = resourcesOfType(template, 'AWS::SQS::Queue').find(
      ([, r]) => r.Properties?.QueueName === 'buyer-chat-tasks-fargate.fifo',
    );
    assert.ok(
      fargateMainQueue,
      'buyer-chat-tasks-fargate.fifo queue must exist in BuyerApiStack',
    );
    const chatQueueJson = JSON.stringify(env.CHAT_TASK_QUEUE_URL ?? {});
    assert.ok(
      chatQueueJson.includes(fargateMainQueue[0]),
      `CHAT_TASK_QUEUE_URL must ref own-stack queue ${fargateMainQueue[0]}, got ${chatQueueJson}`,
    );
    assert.equal(
      chatQueueJson.includes('Fn::ImportValue'),
      false,
      `CHAT_TASK_QUEUE_URL must be same-stack, not an import, got ${chatQueueJson}`,
    );
    assert.equal(env.LEDGER_BACKEND, 'dynamo');
    assert.equal(env.DYNAMODB_TASK_LEDGER_TABLE, 'task-ledger');
    assert.equal(env.DYNAMODB_USER_SETTINGS_TABLE, 'user-settings');
    assert.equal('TASK_LEDGER_TABLE' in env, false);
    assert.equal('USER_SETTINGS_TABLE' in env, false);
    assert.ok(
      JSON.stringify(env.AWS_REGION).includes('AWS::Region'),
      'AWS_REGION must be the Stack region pseudo-parameter intrinsic',
    );
    assert.equal(typeof env.X402_KMS_KEY_ID, 'object');
    // Source-specific export names (not generic Fn::ImportValue): a swap
    // mutant (key ARN instead of key id, or seller URL here) previously
    // survived both env checks.
    assert.ok(
      JSON.stringify(env.X402_KMS_KEY_ID).includes(
        'KmsStack:ExportsOutputRefKey',
      ),
      'X402_KMS_KEY_ID must import the KMS key-id (Ref Key) export',
    );
    assert.equal(typeof env.SELLER_API_URL, 'object');
    const sellerApiUrlJson = JSON.stringify(env.SELLER_API_URL);
    assert.ok(
      sellerApiUrlJson.includes(
        'SellerApiStack:ExportsOutputFnGetAttLoadBalancer',
      ) && sellerApiUrlJson.includes('http://'),
      'SELLER_API_URL must be the seller ALB URL (Join http:// + imported LB DNS export)',
    );
    // Cognito envs: pool id vs client id exports distinguished (a swap
    // mutant must fail, same hardening style as the authorizer above).
    assert.ok(
      JSON.stringify(env.COGNITO_USER_POOL_ID).includes(
        'CognitoStack:ExportsOutputRefUserPool',
      ),
      'COGNITO_USER_POOL_ID must import the user-pool id export',
    );
    assert.ok(
      JSON.stringify(env.COGNITO_USER_POOL_CLIENT_ID).includes(
        'CognitoStack:ExportsOutputRefUserPoolClient',
      ),
      'COGNITO_USER_POOL_CLIENT_ID must import the user-pool-client id export',
    );

    // Plan 45 D4: the buyer-payment role is the task role, and the
    // ledger grant lands on it (grantReadWriteData action set). The
    // role lives in KmsStack, so the attached policy synthesizes there.
    const [, taskDef] = onlyResource(template, 'AWS::ECS::TaskDefinition');
    assert.ok(
      JSON.stringify(taskDef.Properties?.TaskRoleArn ?? {}).includes(
        'KmsStack:ExportsOutputFnGetAttBuyerPaymentRole',
      ),
      'TaskRoleArn must reference the buyer-payment role export from KmsStack',
    );
    const policyJson = resourcesOfType(templates.kms, 'AWS::IAM::Policy')
      .map(([, r]) => JSON.stringify(r.Properties?.PolicyDocument ?? {}))
      .join('\n');
    assert.ok(policyJson.includes('task-ledger'), 'buyer IAM must reference the ledger table');
    assert.ok(policyJson.includes('dynamodb:PutItem'), 'buyer IAM must grant PutItem on the ledger');
    assert.ok(policyJson.includes('dynamodb:GetItem'), 'buyer IAM must grant GetItem on the ledger');
    // Settings-load grant (Plan 62 §6.4): read/write on user-settings.
    assert.ok(policyJson.includes('user-settings'), 'buyer IAM must reference the user-settings table');

    const secrets = secretMap(container);
    assert.deepEqual(Object.keys(secrets), ['SELLER_ADDRESS']);
    assert.equal(typeof secrets.SELLER_ADDRESS, 'object');
    assert.ok(
      JSON.stringify(secrets.SELLER_ADDRESS).includes(
        'SecretsManagerStack:ExportsOutputRefSellerAddress',
      ),
      'buyer SELLER_ADDRESS must import the seller-address secret export',
    );
    assert.equal('SELLER_ADDRESS' in env, false);
  });

  it('health-checks GET /chat with matcher 405 (routing layer live, no auth needed)', () => {
    const [, targetGroup] = onlyResource(
      template,
      'AWS::ElasticLoadBalancingV2::TargetGroup',
    );
    assert.equal(targetGroup.Properties?.HealthCheckPath, '/chat');
    assert.equal(targetGroup.Properties?.Matcher?.HttpCode, '405');
  });

  it('exposes the BuyerApiUrl output', () => {
    assert.ok(template.Outputs?.BuyerApiUrl);
  });
});

describe('web stack (D6.4)', () => {
  const template = templates.web;

  it('has one bucket, one distribution, one OAC and exactly one bucket deployment', () => {
    assert.equal(countOfType(template, 'AWS::S3::Bucket'), 1);
    assert.equal(countOfType(template, 'AWS::CloudFront::Distribution'), 1);
    assert.equal(
      countOfType(template, 'AWS::CloudFront::OriginAccessControl'),
      1,
    );
    assert.equal(
      Object.values(template.Resources ?? {}).filter((r) =>
        r.Type.startsWith('Custom::CDKBucketDeployment'),
      ).length,
      1,
    );
  });

  it('pins SPA fallback, HTTPS redirect and default root object', () => {
    const [, dist] = onlyResource(
      template,
      'AWS::CloudFront::Distribution',
    );
    const config = dist.Properties?.DistributionConfig ?? {};
    assert.equal(config.DefaultRootObject, 'index.html');
    const behaviors = asArray(config.DefaultCacheBehavior);
    assert.equal(behaviors.length, 1);
    assert.equal(
      (behaviors[0] as any).ViewerProtocolPolicy,
      'redirect-to-https',
    );
    const errors = (config.CustomErrorResponses ?? []) as Array<
      Record<string, any>
    >;
    const byStatus = new Map(errors.map((e) => [e.ErrorCode, e]));
    for (const status of [403, 404]) {
      const entry = byStatus.get(status);
      assert.ok(entry, `missing SPA error response for ${status}`);
      assert.equal(entry.ResponseCode, 200);
      assert.equal(entry.ResponsePagePath, '/index.html');
    }
  });

  it('exposes WebsiteBucketName and DistributionDomainName outputs', () => {
    assert.ok(template.Outputs?.WebsiteBucketName);
    assert.ok(template.Outputs?.DistributionDomainName);
  });
});

describe('cognito stack (D6.5)', () => {
  const template = templates.cognito;

  it('has one pool with admin-create-only signup and one secret-less client', () => {
    const [, pool] = onlyResource(template, 'AWS::Cognito::UserPool');
    assert.equal(
      pool.Properties?.AdminCreateUserConfig?.AllowAdminCreateUserOnly,
      true,
    );
    const [, client] = onlyResource(template, 'AWS::Cognito::UserPoolClient');
    assert.equal('ClientSecret' in (client.Properties ?? {}), false);
    assert.equal(client.Properties?.GenerateSecret, false);
  });

  it('exposes UserPoolId and UserPoolClientId outputs', () => {
    assert.ok(template.Outputs?.UserPoolId);
    assert.ok(template.Outputs?.UserPoolClientId);
  });
});

describe('kms stack (D6.6)', () => {
  const template = templates.kms;

  it('pins the asymmetric key shape and RETAIN', () => {
    const [, key] = onlyResource(template, 'AWS::KMS::Key');
    assert.equal(key.Properties?.KeySpec, 'ECC_SECG_P256K1');
    assert.equal(key.Properties?.KeyUsage, 'SIGN_VERIFY');
    assert.equal(key.DeletionPolicy, 'Retain');
  });

  it('grants kms:Sign to exactly the buyer-payment role and no other principal', () => {
    const [roleId, role] = onlyResource(template, 'AWS::IAM::Role');
    assert.equal(role.Properties?.RoleName, 'buyer-payment');
    const trust = role.Properties?.AssumeRolePolicyDocument ?? {};
    const trustStatements = asArray(trust.Statement) as Array<
      Record<string, any>
    >;
    assert.ok(
      trustStatements.some(
        (s) => s.Principal?.Service === 'ecs-tasks.amazonaws.com',
      ),
      'role must be trusted by ecs-tasks.amazonaws.com',
    );

    const [, key] = onlyResource(template, 'AWS::KMS::Key');
    const statements = asArray(
      key.Properties?.KeyPolicy?.Statement,
    ) as Array<Record<string, any>>;
    // Intent (spec D6.6 + brief note): exactly one statement grants the
    // literal action kms:Sign, and its principal is the buyer-payment role.
    // CDK also emits the default account-root enable-IAM statement
    // (kms:* to :root); that is not a kms:Sign grant to another principal
    // in this sense and is recorded in the handoff, not fought here.
    const signStatements = statements.filter((s) =>
      asArray(s.Action).includes('kms:Sign'),
    );
    assert.equal(
      signStatements.length,
      1,
      `expected exactly one kms:Sign statement, got ${JSON.stringify(signStatements)}`,
    );
    const principalJson = JSON.stringify(signStatements[0].Principal ?? {});
    assert.ok(
      principalJson.includes(roleId),
      'kms:Sign principal must be the buyer-payment role logical id',
    );
    assert.equal(principalJson.includes(':root'), false);
    assert.equal(principalJson.includes('*'), false);
    // Any wildcard sign-capable grant (kms:* / *) must likewise be to the
    // role or the account root (the CDK root-enable statement); a mutant
    // adding kms:* to another principal previously survived the literal
    // kms:Sign filter above.
    for (const s of statements) {
      const actions = asArray(s.Action).map(String);
      if (
        actions.includes('kms:Sign') ||
        actions.includes('kms:*') ||
        actions.includes('*')
      ) {
        const pj = JSON.stringify(s.Principal ?? {});
        assert.ok(
          pj.includes(roleId) || pj.includes(':root'),
          'sign-capable grant principal must be the buyer-payment role or account root',
        );
      }
    }
  });

  it('grants kms:GetPublicKey to exactly the buyer-payment role and no other principal', () => {
    const [roleId, role] = onlyResource(template, 'AWS::IAM::Role');
    assert.equal(role.Properties?.RoleName, 'buyer-payment');
    const [, key] = onlyResource(template, 'AWS::KMS::Key');
    const statements = asArray(
      key.Properties?.KeyPolicy?.Statement,
    ) as Array<Record<string, any>>;
    // Payer derivation (Plan 45 §4.4 deferral): exactly one statement
    // grants the literal action kms:GetPublicKey, to the buyer-payment
    // role only — never :root, never '*'.
    const getPublicKeyStatements = statements.filter((s) =>
      asArray(s.Action).includes('kms:GetPublicKey'),
    );
    assert.equal(
      getPublicKeyStatements.length,
      1,
      `expected exactly one kms:GetPublicKey statement, got ${JSON.stringify(getPublicKeyStatements)}`,
    );
    const principalJson = JSON.stringify(getPublicKeyStatements[0].Principal ?? {});
    assert.ok(
      principalJson.includes(roleId),
      'kms:GetPublicKey principal must be the buyer-payment role logical id',
    );
    assert.equal(principalJson.includes(':root'), false);
    assert.equal(principalJson.includes('*'), false);
  });

  it('exposes KeyId, KeyArn and BuyerPaymentRoleArn outputs', () => {
    assert.ok(template.Outputs?.KeyId);
    assert.ok(template.Outputs?.KeyArn);
    assert.ok(template.Outputs?.BuyerPaymentRoleArn);
  });
});

describe('secrets stack (D6.7)', () => {
  const template = templates.secrets;

  it('creates exactly the three pinned valueless secrets', () => {
    const found = resourcesOfType(
      template,
      'AWS::SecretsManager::Secret',
    );
    assert.equal(found.length, 3);
    const names = found
      .map(([, r]) => r.Properties?.Name)
      .sort();
    assert.deepEqual(names, [
      'challenge2/cdp-credentials',
      'challenge2/facilitator-api-key',
      'challenge2/seller-address',
    ]);
    for (const [, secret] of found) {
      assert.equal('SecretString' in (secret.Properties ?? {}), false);
    }
  });

  it('exposes the three ARN outputs', () => {
    assert.ok(template.Outputs?.SellerAddressSecretArn);
    assert.ok(template.Outputs?.FacilitatorApiKeySecretArn);
    assert.ok(template.Outputs?.CdpCredentialsSecretArn);
  });
});

describe('cross-cutting (D6.8)', () => {
  it('no template carries secret values, placeholder image or VPC lookup context keys; /tasks banned outside buyer (Plan 63 S2)', () => {
    for (const [name, template] of Object.entries(templates)) {
      const json = JSON.stringify(template);
      assert.equal(json.includes('SecretString'), false, `${name}: SecretString`);
      // Plan 63 S2: the buyer template legitimately carries /chat/tasks
      // routes; every other template stays banned from /tasks.
      if (name !== 'buyer') {
        assert.equal(json.includes('/tasks'), false, `${name}: /tasks`);
      }
      assert.equal(json.includes('amazonlinux'), false, `${name}: amazonlinux`);
      assert.equal(json.includes('vpc-id'), false, `${name}: vpc-id context`);
      assert.equal(
        json.includes('availability-zones'),
        false,
        `${name}: availability-zones context`,
      );
    }
  });

  it('every pinned output carries an intrinsic value, never a literal (D1)', () => {
    // Presence-only checks elsewhere let a wrong-literal output mutant
    // pass (e.g. SellerApiUrl = 'http://example.com'). At synth every
    // URL/ARN/ID output value is a Ref/GetAtt/Join intrinsic object.
    const pinned: Record<string, string[]> = {
      seller: ['SellerApiUrl'],
      buyer: ['BuyerApiUrl'],
      web: ['WebsiteBucketName', 'DistributionDomainName'],
      cognito: ['UserPoolId', 'UserPoolClientId'],
      kms: ['KeyId', 'KeyArn', 'BuyerPaymentRoleArn'],
      secrets: [
        'SellerAddressSecretArn',
        'FacilitatorApiKeySecretArn',
        'CdpCredentialsSecretArn',
      ],
    };
    for (const [name, outputs] of Object.entries(pinned)) {
      const template = templates[name as keyof typeof templates];
      for (const output of outputs) {
        const value = (
          template.Outputs?.[output] as Record<string, any> | undefined
        )?.Value;
        assert.equal(
          typeof value,
          'object',
          `${name}.${output} must be an intrinsic object, got ${JSON.stringify(value)}`,
        );
        assert.notEqual(value, null, `${name}.${output} must be present`);
      }
    }
  });
});
