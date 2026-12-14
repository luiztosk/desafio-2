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
// The key policy grants kms:Sign and kms:GetPublicKey (payer-address
// derivation from the key public key, Plan 45 §4.4 deferral) to that
// role only. Note: CDK also emits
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
    // bedrock:InvokeModelWithResponseStream only. CRIS destination-region
    // evaluation + the 2026-12-13 live AccessDenied on the us-east-2
    // foundation-model ARN prove the destination ARNs are required, so
    // the two section 7 exact ARNs are kept and the two exact destination
    // foundation-model ARNs (us-east-2, us-west-2) are added -- no
    // wildcards. Granted on the role-defining stack so BOTH the Fargate
    // task role and the Lambda execution role (same role object) are
    // covered.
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
          Stack.of(this).formatArn({
            service: 'bedrock',
            resource: 'foundation-model',
            resourceName: 'anthropic.claude-haiku-4-5-20251001-v1:0',
            account: '',
            region: 'us-east-2',
          }),
          Stack.of(this).formatArn({
            service: 'bedrock',
            resource: 'foundation-model',
            resourceName: 'anthropic.claude-haiku-4-5-20251001-v1:0',
            account: '',
            region: 'us-west-2',
          }),
        ],
      }),
    );

    this.key.addToResourcePolicy(
      new PolicyStatement({
        actions: ['kms:Sign', 'kms:GetPublicKey'],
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
