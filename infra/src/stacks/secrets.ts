import {
  CfnOutput,
  CfnResource,
  RemovalPolicy,
  Stack,
  StackProps,
} from 'aws-cdk-lib';
import { Secret } from 'aws-cdk-lib/aws-secretsmanager';
import { Construct } from 'constructs';

// Valueless-by-design secret (Plan 31 D1/D3): CDK's L2 Secret defaults to
// emitting GenerateSecretString, which would put generated secret material
// (and the SecretString substring §4 forbids) in the template. The deletion
// override drops that property so the secret ships empty; an operator
// populates it out of band before any deploy (Plan 31 §5.6 / R7).
function valuelessSecret(
  scope: Construct,
  id: string,
  secretName: string,
): Secret {
  const secret = new Secret(scope, id, {
    secretName,
    removalPolicy: RemovalPolicy.RETAIN,
  });
  (secret.node.defaultChild as CfnResource).addPropertyDeletionOverride(
    'GenerateSecretString',
  );
  return secret;
}

// Synth-only secret containers (Plan 31 D1/D3): no values are ever set in
// code or templates. An operator populates the secrets out of band before
// any deploy (Plan 31 §5.6 / R7).
export class SecretsManagerStack extends Stack {
  public readonly sellerAddressSecret: Secret;
  public readonly facilitatorApiKeySecret: Secret;
  public readonly cdpCredentialsSecret: Secret;

  constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props);

    this.sellerAddressSecret = valuelessSecret(
      this,
      'SellerAddress',
      'challenge2/seller-address',
    );
    this.facilitatorApiKeySecret = valuelessSecret(
      this,
      'FacilitatorApiKey',
      'challenge2/facilitator-api-key',
    );
    this.cdpCredentialsSecret = valuelessSecret(
      this,
      'CdpCredentials',
      'challenge2/cdp-credentials',
    );

    new CfnOutput(this, 'SellerAddressSecretArn', {
      value: this.sellerAddressSecret.secretArn,
    });
    new CfnOutput(this, 'FacilitatorApiKeySecretArn', {
      value: this.facilitatorApiKeySecret.secretArn,
    });
    new CfnOutput(this, 'CdpCredentialsSecretArn', {
      value: this.cdpCredentialsSecret.secretArn,
    });
  }
}
