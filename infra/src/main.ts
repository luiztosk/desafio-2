import { App, Stack, StackProps, CfnOutput } from 'aws-cdk-lib';
import { Construct } from 'constructs';

// Placeholder: preencher com os stacks de seller-api, buyer-api, web, Cognito, DynamoDB, KMS (§D.1).
// Deploy é sempre manual: npx cdk deploy --all (CI/CD não faz deploy).
class Desafio2Stack extends Stack {
  constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props);
    new CfnOutput(this, 'SellerApiUrl', { value: 'https://placeholder' });
    new CfnOutput(this, 'BuyerApiUrl', { value: 'https://placeholder' });
  }
}

const app = new App();
new Desafio2Stack(app, 'Desafio2Stack');
app.synth();
