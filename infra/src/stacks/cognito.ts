import { CfnOutput, RemovalPolicy, Stack, StackProps } from 'aws-cdk-lib';
import { UserPool, UserPoolClient, UserPoolGroup } from 'aws-cdk-lib/aws-cognito';
import { Construct } from 'constructs';

// Invite-only pool (Plan 31 D1, hardened by Plan 55 §D1/D3/D4.1): no
// public self sign-up; users are created by an operator or an Admins
// member via the buyer invite endpoint, never by the pool itself.
// The pool is the sole identity store, so it is RETAINed and
// deletion-protected (losing every account must never be a plain
// `cdk destroy`); changing those two props is not a replacement.
export class CognitoStack extends Stack {
  public readonly userPool: UserPool;
  public readonly userPoolClient: UserPoolClient;
  public readonly adminsGroup: UserPoolGroup;

  constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props);

    this.userPool = new UserPool(this, 'UserPool', {
      selfSignUpEnabled: false,
      removalPolicy: RemovalPolicy.RETAIN,
      deletionProtection: true,
      // Invitation email (Plan 55 §D4.1): user-facing pt-BR copy in
      // Cognito's HTML subset; {username} is the email address and
      // {####} the Cognito-generated temporary password. No app URL
      // is hardcoded (the deployed origin is an operator fact).
      userInvitation: {
        emailSubject: 'Seu convite para o desafio-2',
        emailBody:
          'Olá, {username}!<br/>' +
          'Um administrador criou esta conta para você no desafio-2.<br/>' +
          'Senha temporária: {####}<br/>' +
          'Você precisará definir uma nova senha no primeiro acesso.',
      },
    });
    this.adminsGroup = new UserPoolGroup(this, 'AdminsGroup', {
      userPool: this.userPool,
      groupName: 'Admins',
    });
    this.userPoolClient = new UserPoolClient(this, 'UserPoolClient', {
      userPool: this.userPool,
      generateSecret: false,
      // Plan 55 §D3: SRP preferred by Amplify, USER_PASSWORD_AUTH the
      // documented fallback; both are in-place client updates.
      authFlows: { userPassword: true, userSrp: true },
    });

    new CfnOutput(this, 'UserPoolId', { value: this.userPool.userPoolId });
    new CfnOutput(this, 'UserPoolClientId', {
      value: this.userPoolClient.userPoolClientId,
    });
  }
}
