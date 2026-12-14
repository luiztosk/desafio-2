import { App, CfnOutput, RemovalPolicy, Stack, StackProps } from 'aws-cdk-lib';
import {
  AttributeType,
  BillingMode,
  Table,
  TableEncryption,
} from 'aws-cdk-lib/aws-dynamodb';
import { Construct } from 'constructs';
import { seedBundleSha256 } from './seed/mapping';
import { SEED_COUPONS, SEED_PRODUCTS } from './seed/snapshot';
import { SecretsManagerStack } from './stacks/secrets';
import { CognitoStack } from './stacks/cognito';
import { KmsStack } from './stacks/kms';
import { SellerApiStack } from './stacks/seller-api';
import { BuyerApiStack } from './stacks/buyer-api';
import { SellerLambdaStack } from './stacks/seller-lambda';
import { BuyerLambdaStack } from './stacks/buyer-lambda';
import { BuyerWsStack } from './stacks/buyer-ws';
import { WebStack } from './stacks/web';

// Deploy is always manual: npx cdk deploy --all (CI/CD never deploys).
class Challenge2Stack extends Stack {
  constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props);

    const taskLedger = new Table(this, 'TaskLedger', {
      tableName: 'task-ledger',
      partitionKey: { name: 'pk', type: AttributeType.STRING },
      sortKey: { name: 'sk', type: AttributeType.STRING },
      billingMode: BillingMode.PAY_PER_REQUEST,
      encryption: TableEncryption.AWS_MANAGED,
      removalPolicy: RemovalPolicy.RETAIN,
    });
    const userSettings = new Table(this, 'UserSettings', {
      tableName: 'user-settings',
      partitionKey: { name: 'user_id', type: AttributeType.STRING },
      billingMode: BillingMode.PAY_PER_REQUEST,
      encryption: TableEncryption.AWS_MANAGED,
      removalPolicy: RemovalPolicy.RETAIN,
    });
    const productCatalog = new Table(this, 'ProductCatalog', {
      tableName: 'product-catalog',
      partitionKey: { name: 'product_id', type: AttributeType.STRING },
      billingMode: BillingMode.PAY_PER_REQUEST,
      encryption: TableEncryption.AWS_MANAGED,
      removalPolicy: RemovalPolicy.DESTROY,
    });
    const coupons = new Table(this, 'Coupons', {
      tableName: 'coupons',
      partitionKey: { name: 'coupon_code', type: AttributeType.STRING },
      billingMode: BillingMode.PAY_PER_REQUEST,
      encryption: TableEncryption.AWS_MANAGED,
      removalPolicy: RemovalPolicy.DESTROY,
    });

    new CfnOutput(this, 'TaskLedgerTableName', { value: taskLedger.tableName });
    new CfnOutput(this, 'UserSettingsTableName', { value: userSettings.tableName });
    new CfnOutput(this, 'ProductCatalogTableName', { value: productCatalog.tableName });
    new CfnOutput(this, 'CouponsTableName', { value: coupons.tableName });
    new CfnOutput(this, 'SeedProductCount', {
      value: String(Object.keys(SEED_PRODUCTS).length),
    });
    new CfnOutput(this, 'SeedCouponCount', {
      value: String(Object.keys(SEED_COUPONS).length),
    });
    new CfnOutput(this, 'SeedBundleSha256', {
      value: seedBundleSha256(SEED_PRODUCTS, SEED_COUPONS),
    });
  }
}

const app = new App({ outdir: process.env.CDK_OUTDIR ?? 'cdk.out' });
new Challenge2Stack(app, 'Challenge2Stack');
const secretsStack = new SecretsManagerStack(app, 'SecretsManagerStack');
const cognitoStack = new CognitoStack(app, 'CognitoStack');
// Plan 52 D8: Lambda hosting is opt-in (LAMBDA_HOSTING=1 exactly);
// the default synth keeps the honest 7 templates (§17: KmsStack SQS
// grants are unconditional; only the trust principal follows the flag).
const lambdaHosting = process.env.LAMBDA_HOSTING === '1';
const kmsStack = new KmsStack(app, 'KmsStack', {
  allowLambdaSign: lambdaHosting,
});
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
new WebStack(app, 'WebStack');
if (lambdaHosting) {
  const sellerLambdaStack = new SellerLambdaStack(app, 'SellerLambdaStack', {
    sellerAddressSecret: secretsStack.sellerAddressSecret,
    cdpCredentialsSecret: secretsStack.cdpCredentialsSecret,
  });
  const buyerWsStack = new BuyerWsStack(app, 'BuyerWsStack', {
    cognitoStack,
    kmsStack,
  });
  new BuyerLambdaStack(app, 'BuyerLambdaStack', {
    cognitoStack,
    kmsStack,
    wsStack: buyerWsStack,
    sellerAddressSecret: secretsStack.sellerAddressSecret,
    sellerApiUrl: sellerLambdaStack.apiUrl,
  });
}
app.synth();
