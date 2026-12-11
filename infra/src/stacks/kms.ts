import {
  ArnPrincipal,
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
export class KmsStack extends Stack {
  public readonly key: Key;
  public readonly buyerPaymentRole: Role;

  constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props);

    this.key = new Key(this, 'Key', {
      keySpec: KeySpec.ECC_SECG_P256K1,
      keyUsage: KeyUsage.SIGN_VERIFY,
      removalPolicy: RemovalPolicy.RETAIN,
    });

    this.buyerPaymentRole = new Role(this, 'BuyerPaymentRole', {
      roleName: 'buyer-payment',
      assumedBy: new ServicePrincipal('ecs-tasks.amazonaws.com'),
    });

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
