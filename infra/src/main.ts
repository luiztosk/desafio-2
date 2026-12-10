import { App, Stack, StackProps, CfnOutput } from 'aws-cdk-lib';
import { Construct } from 'constructs';

// Placeholder: fill in with the seller-api, buyer-api, web, Cognito, DynamoDB, KMS stacks (§D.1).
// Deploy is always manual: npx cdk deploy --all (CI/CD never deploys).
class Challenge2Stack extends Stack {
  constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props);
    new CfnOutput(this, 'SellerApiUrl', { value: 'https://placeholder' });
    new CfnOutput(this, 'BuyerApiUrl', { value: 'https://placeholder' });
  }
}

const app = new App();
new Challenge2Stack(app, 'Challenge2Stack');
app.synth();
