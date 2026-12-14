import { CfnOutput, Duration, Stack, StackProps } from 'aws-cdk-lib';
import * as apigwv2 from 'aws-cdk-lib/aws-apigatewayv2';
import * as integrations from 'aws-cdk-lib/aws-apigatewayv2-integrations';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import { Secret } from 'aws-cdk-lib/aws-secretsmanager';
import { Construct } from 'constructs';
import { REPO_ROOT, RUNTIME_ASSET_EXCLUDES } from './fargate-api';

export interface SellerLambdaStackProps extends StackProps {
  sellerAddressSecret: Secret;
  cdpCredentialsSecret: Secret;
}

// Public seller API on Lambda + HTTP API (Plan 52 D1/D6): a dedicated
// Lambda image (Plan 52 §9 — public.ecr.aws/lambda/python base with the
// Runtime Interface Client, CMD app.handler in the image; the CDK cmd
// override below pins the same handler at deploy time). The Fargate
// python:slim+uvicorn image cannot start under Lambda
// (Runtime.InvalidEntrypoint). No authorizer (public, x402-gated),
// mirroring the Fargate public ALB. Secret values reach the app through
// the D4 entrypoint loader fed by the *_SECRET_ARN plumbing envs; the
// app-read names are never plain Lambda env.
export class SellerLambdaStack extends Stack {
  public readonly lambdaFunction: lambda.Function;
  public readonly httpApi: apigwv2.HttpApi;
  public readonly apiUrl: string;

  constructor(scope: Construct, id: string, props: SellerLambdaStackProps) {
    super(scope, id, props);

    // Lib 2.279.0: DockerImageCode.fromImageAsset serves
    // DockerImageFunction only; the Code-subclass factory for
    // lambda.Function is AssetImageCode (same AssetImageCodeProps,
    // cmd override probed into ImageConfig.Command at synth).
    this.lambdaFunction = new lambda.Function(this, 'Function', {
      code: new lambda.AssetImageCode(REPO_ROOT, {
        file: 'infra/runtime/seller-lambda/Dockerfile',
        exclude: RUNTIME_ASSET_EXCLUDES,
        cmd: ['app.handler'],
      }),
      runtime: lambda.Runtime.FROM_IMAGE,
      handler: lambda.Handler.FROM_IMAGE,
      memorySize: 512,
      timeout: Duration.seconds(29),
      architecture: lambda.Architecture.X86_64,
      environment: {
        SELLER_CATALOG_BACKEND: 'dynamo',
        DYNAMODB_PRODUCT_CATALOG_TABLE: 'product-catalog',
        DYNAMODB_COUPONS_TABLE: 'coupons',
        SELLER_ADDRESS_SECRET_ARN: props.sellerAddressSecret.secretArn,
        CDP_CREDENTIALS_SECRET_ARN: props.cdpCredentialsSecret.secretArn,
      },
    });

    // Lambda runtime injects AWS_REGION and other reserved variables
    // itself; reserved keys must never be set in template env —
    // CreateFunction rejects them (live CREATE_FAILED, 2026-12-13).

    // Catalog read path (Plan 34): identical literals/grants to
    // SellerApiStack. fromTableName creates no table resource here.
    // No role was supplied, so CDK auto-created the execution role;
    // capture it once for the grants (typed guard, never a cast).
    const role = this.lambdaFunction.role;
    if (!role) {
      throw new Error('SellerLambdaStack: auto-created role missing');
    }
    dynamodb.Table.fromTableName(this, 'ProductCatalogTable', 'product-catalog')
      .grantReadData(role);
    dynamodb.Table.fromTableName(this, 'CouponsTable', 'coupons')
      .grantReadData(role);
    props.sellerAddressSecret.grantRead(role);
    props.cdpCredentialsSecret.grantRead(role);

    this.httpApi = new apigwv2.HttpApi(this, 'HttpApi');
    const integration = new integrations.HttpLambdaIntegration(
      'LambdaIntegration',
      this.lambdaFunction,
      {
        payloadFormatVersion: apigwv2.PayloadFormatVersion.VERSION_2_0,
      },
    );

    new apigwv2.HttpRoute(this, 'OffersRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with('/offers', apigwv2.HttpMethod.GET),
      integration,
    });
    new apigwv2.HttpRoute(this, 'AggregatorCouponsRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with(
        '/agregador/cupons',
        apigwv2.HttpMethod.GET,
      ),
      integration,
    });
    new apigwv2.HttpRoute(this, 'StoreCouponsRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with(
        '/loja/cupons/aplicaveis',
        apigwv2.HttpMethod.POST,
      ),
      integration,
    });
    new apigwv2.HttpRoute(this, 'ShippingQuotesRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with(
        '/entregas/cotacoes',
        apigwv2.HttpMethod.POST,
      ),
      integration,
    });
    new apigwv2.HttpRoute(this, 'CatalogProductRoute', {
      httpApi: this.httpApi,
      routeKey: apigwv2.HttpRouteKey.with(
        '/catalog/products/{product_id}',
        apigwv2.HttpMethod.GET,
      ),
      integration,
    });

    this.apiUrl = this.httpApi.apiEndpoint;

    new CfnOutput(this, 'SellerLambdaApiUrl', { value: this.apiUrl });
  }
}
