import {
  ArnPrincipal,
  CompositePrincipal,
  PolicyStatement,
  Role,
  ServicePrincipal,
} from 'aws-cdk-lib/aws-iam';
import { Key, KeySpec, KeyUsage } from 'aws-cdk-lib/aws-kms';
import { CfnOutput, RemovalPolicy, Stack, StackProps } from 'aws-cdk-lib';
import { Construct } from 'constructs';

// Asymmetric signing key + the buyer-payment task role (Plan 31 D1).
// The key policy grants kms:Sign to that role only. Note: CDK also emits
// its default account-root enable-IAM statement on every KMS key; that is
// the standard root-enable statement, not a Sign grant added by this code.
// allowLambdaSign (Plan 52 D5, default false) additionally trusts the
// Lambda principal so the same deployed role can execute the buyer
// Lambda; the default synth stays byte-identical to the Fargate-only shape.
export interface KmsStackProps extends StackProps {
  allowLambdaSign?: boolean;
}

export class KmsStack extends Stack {
  public readonly key: Key;
  public readonly buyerPaymentRole: Role;

  constructor(scope: Construct, id: string, props?: KmsStackProps) {
    super(scope, id, props);

    this.key = new Key(this, 'Key', {
      keySpec: KeySpec.ECC_SECG_P256K1,
      keyUsage: KeyUsage.SIGN_VERIFY,
      removalPolicy: RemovalPolicy.RETAIN,
    });

    this.buyerPaymentRole = new Role(this, 'BuyerPaymentRole', {
      roleName: 'buyer-payment',
      assumedBy: props?.allowLambdaSign
        ? new CompositePrincipal(
            new ServicePrincipal('ecs-tasks.amazonaws.com'),
            new ServicePrincipal('lambda.amazonaws.com'),
          )
        : new ServicePrincipal('ecs-tasks.amazonaws.com'),
    });

    // Strands BedrockModel streams via ConverseStream ->
    // bedrock:InvokeModelWithResponseStream only. Live PR #58 evidence
    // proves CRIS evaluates the account-scoped inference-profile ARN
    // for this invocation (the denial named it despite the system-form
    // grant), so the `aws`-account profile ARN is a proven-dead grant
    // for this path and is removed; the foundation-model ARN is
    // retained because the PR #57 error shift proved IAM passes for
    // that form and CRIS routing may evaluate the underlying model --
    // both exact ARNs only, no wildcards. Granted on the role-defining
    // stack so BOTH the Fargate task role and the Lambda execution
    // role (same role object) are covered.
    this.buyerPaymentRole.addToPolicy(
      new PolicyStatement({
        actions: ['bedrock:InvokeModelWithResponseStream'],
        resources: [
          Stack.of(this).formatArn({
            service: 'bedrock',
            resource: 'foundation-model',
            resourceName: 'anthropic.claude-haiku-4-5-20251001-v1:0',
            account: '',
          }),
          Stack.of(this).formatArn({
            service: 'bedrock',
            resource: 'inference-profile',
            resourceName: 'us.anthropic.claude-haiku-4-5-20251001-v1:0',
            account: Stack.of(this).account,
          }),
        ],
      }),
    );

    this.key.addToResourcePolicy(
      new PolicyStatement({
        actions: ['kms:Sign'],
        principals: [new ArnPrincipal(this.buyerPaymentRole.roleArn)],
        resources: ['*'],
      }),
    );

    new CfnOutput(this, 'KeyId', { value: this.key.keyId });
    new CfnOutput(this, 'KeyArn', { value: this.key.keyArn });
    new CfnOutput(this, 'BuyerPaymentRoleArn', {
      value: this.buyerPaymentRole.roleArn,
    });
  }
}
