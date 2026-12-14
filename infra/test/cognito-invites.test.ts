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

// Cognito login hardening + admin invites (Plan 55 slice A §D1/D3/D4.1/
// D5.2). One App wired as the gated main.ts wires it (allowLambdaSign
// true, both buyer variants). Stack modules only — never main.ts.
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

const templates = {
  cognito: Template.fromStack(cognitoStack).toJSON() as TemplateJson,
  kms: Template.fromStack(kmsStack).toJSON() as TemplateJson,
  seller: Template.fromStack(sellerApiStack).toJSON() as TemplateJson,
  sellerLambda: Template.fromStack(sellerLambdaStack).toJSON() as TemplateJson,
  buyer: Template.fromStack(buyerApiStack).toJSON() as TemplateJson,
  buyerLambda: Template.fromStack(buyerLambdaStack).toJSON() as TemplateJson,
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
  UpdateReplacePolicy?: string;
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

const INVITE_ACTIONS = [
  'cognito-idp:AdminAddUserToGroup',
  'cognito-idp:AdminCreateUser',
  'cognito-idp:AdminResetUserPassword',
];

describe('cognito stack hardening (Plan 55 D1/D3/D4.1)', () => {
  const template = templates.cognito;

  it('pins exactly one Admins group', () => {
    const [, group] = onlyResource(template, 'AWS::Cognito::UserPoolGroup');
    assert.equal(group.Properties?.GroupName, 'Admins');
    assert.equal(
      JSON.stringify(group.Properties?.UserPoolId ?? {}).includes('Ref'),
      true,
      'group must reference the pool in this stack',
    );
  });

  it('retains and deletion-protects the pool (no silent account loss)', () => {
    const [, pool] = onlyResource(template, 'AWS::Cognito::UserPool');
    assert.equal(pool.Properties?.DeletionProtection, 'ACTIVE');
    assert.equal(pool.DeletionPolicy, 'Retain');
    assert.equal(pool.UpdateReplacePolicy, 'Retain');
    assert.equal(
      pool.Properties?.AdminCreateUserConfig?.AllowAdminCreateUserOnly,
      true,
    );
  });

  it('pins the pt-BR invitation template with Cognito placeholders, no URL', () => {
    const [, pool] = onlyResource(template, 'AWS::Cognito::UserPool');
    const invite =
      pool.Properties?.AdminCreateUserConfig?.InviteMessageTemplate ?? {};
    assert.equal(typeof invite.EmailSubject, 'string');
    assert.ok(
      (invite.EmailSubject as string).includes('desafio-2'),
      'subject must name the app',
    );
    const body = String(invite.EmailMessage ?? '');
    for (const needle of ['{username}', '{####}', '<br/>', 'nova senha']) {
      assert.ok(body.includes(needle), `invitation body must contain ${needle}`);
    }
    assert.equal(body.includes('http'), false, 'no hardcoded app URL');
    assert.equal(
      JSON.stringify(template).includes('SecretString'),
      false,
      'no secret values in the cognito template',
    );
  });

  it('pins USER_PASSWORD_AUTH + USER_SRP_AUTH on a secret-less client', () => {
    const [, client] = onlyResource(template, 'AWS::Cognito::UserPoolClient');
    assert.equal(client.Properties?.GenerateSecret, false);
    assert.equal('ClientSecret' in (client.Properties ?? {}), false);
    const flows = asArray(client.Properties?.ExplicitAuthFlows).map(String);
    assert.ok(flows.includes('ALLOW_USER_PASSWORD_AUTH'), `flows: ${flows}`);
    assert.ok(flows.includes('ALLOW_USER_SRP_AUTH'), `flows: ${flows}`);
    assert.equal(
      flows.includes('ALLOW_ADMIN_USER_PASSWORD_AUTH'),
      false,
      `admin flow must stay off, flows: ${flows}`,
    );
    assert.equal(
      flows.includes('ALLOW_USER_PASSWORD_AUTH') &&
        flows.includes('ALLOW_SIGNUP') === false,
      true,
    );
  });
});

describe('admin invites route + IAM (Plan 55 D5.1/D5.2)', () => {
  it('registers POST /admin/invites under the JWT authorizer in both buyer stacks', () => {
    for (const [name, template] of [
      ['buyer', templates.buyer],
      ['buyerLambda', templates.buyerLambda],
    ] as Array<[string, TemplateJson]>) {
      const [authorizerId] = onlyResource(
        template,
        'AWS::ApiGatewayV2::Authorizer',
      );
      const invites = resourcesOfType(
        template,
        'AWS::ApiGatewayV2::Route',
      ).filter(([, r]) => r.Properties?.RouteKey === 'POST /admin/invites');
      assert.equal(invites.length, 1, `${name}: exactly one invites route`);
      const [, route] = invites[0];
      assert.equal(route.Properties?.AuthorizationType, 'JWT', name);
      assert.ok(
        JSON.stringify(route.Properties?.AuthorizerId ?? {}).includes(
          authorizerId,
        ),
        `${name}: invites route must carry the JWT authorizer`,
      );
    }
  });

  it('grants exactly the 3 invite actions scoped to the pool ARN, no AdminGetUser', () => {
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
    const cognitoActions = new Set<string>();
    for (const s of statements) {
      for (const action of asArray(s.Action).map(String)) {
        if (action.startsWith('cognito-idp:')) cognitoActions.add(action);
      }
    }
    assert.deepEqual([...cognitoActions].sort(), INVITE_ACTIONS);
    const inviteStatements = statements.filter((s) =>
      asArray(s.Action)
        .map(String)
        .some((a) => a.startsWith('cognito-idp:')),
    );
    assert.ok(inviteStatements.length >= 1, 'invite IAM statement present');
    for (const s of inviteStatements) {
      assert.deepEqual(
        [...new Set(asArray(s.Action).map(String))].sort(),
        INVITE_ACTIONS,
        'each invite statement carries exactly the 3 actions',
      );
      const resources = JSON.stringify(s.Resource ?? {});
      assert.ok(
        resources.includes('UserPool') && resources.includes('Arn'),
        `invite resources must scope to the pool ARN, got ${resources}`,
      );
    }
    for (const [name, template] of Object.entries(templates)) {
      assert.equal(
        JSON.stringify(template).includes('AdminGetUser'),
        false,
        `${name}: AdminGetUser must never be granted`,
      );
    }
  });

  it('leaves both seller stacks untouched (no invites route, no Cognito admin IAM)', () => {
    for (const [name, template] of [
      ['seller', templates.seller],
      ['sellerLambda', templates.sellerLambda],
    ] as Array<[string, TemplateJson]>) {
      const json = JSON.stringify(template);
      assert.equal(json.includes('/admin/invites'), false, name);
      assert.equal(json.includes('cognito-idp:Admin'), false, name);
    }
  });
});
