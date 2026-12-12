// LOCAL-ONLY one-shot init service (Plan 36 D6). Never used in
// production/AWS: creates the four Plan 25 D1 tables in DynamoDB Local
// and seeds product-catalog/coupons via the compiled mapping/snapshot.
const {
  DynamoDBClient,
  CreateTableCommand,
  BatchWriteItemCommand,
} = require("@aws-sdk/client-dynamodb");
const { productToItem, couponToItem } = require("../dist/src/seed/mapping.js");
const { SEED_PRODUCTS, SEED_COUPONS } = require("../dist/src/seed/snapshot.js");

const PRODUCT_CATALOG_TABLE = process.env.PRODUCT_CATALOG_TABLE ?? "product-catalog";
const COUPONS_TABLE = process.env.COUPONS_TABLE ?? "coupons";
const CHUNK_SIZE = 25;
const MAX_WRITE_ATTEMPTS = 5;
const MAX_CREATE_ATTEMPTS = 30;
const CREATE_RETRY_MS = 2000;

function hashKeyTable(tableName, attributeName) {
  return {
    TableName: tableName,
    KeySchema: [{ AttributeName: attributeName, KeyType: "HASH" }],
    AttributeDefinitions: [{ AttributeName: attributeName, AttributeType: "S" }],
    BillingMode: "PAY_PER_REQUEST",
  };
}

const TABLES = [
  {
    TableName: "task-ledger",
    KeySchema: [
      { AttributeName: "pk", KeyType: "HASH" },
      { AttributeName: "sk", KeyType: "RANGE" },
    ],
    AttributeDefinitions: [
      { AttributeName: "pk", AttributeType: "S" },
      { AttributeName: "sk", AttributeType: "S" },
    ],
    BillingMode: "PAY_PER_REQUEST",
  },
  hashKeyTable("user-settings", "user_id"),
  hashKeyTable(PRODUCT_CATALOG_TABLE, "product_id"),
  hashKeyTable(COUPONS_TABLE, "coupon_code"),
];

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function createTablesWithRetry(client) {
  let lastError = null;
  for (let attempt = 1; attempt <= MAX_CREATE_ATTEMPTS; attempt += 1) {
    try {
      for (const table of TABLES) {
        try {
          await client.send(new CreateTableCommand(table));
        } catch (error) {
          if (error && error.name === "ResourceInUseException") {
            continue;
          }
          throw error;
        }
      }
      return;
    } catch (error) {
      lastError = error;
      if (attempt === MAX_CREATE_ATTEMPTS) {
        break;
      }
      await sleep(CREATE_RETRY_MS);
    }
  }
  throw lastError;
}

function buildProductItems() {
  return Object.entries(SEED_PRODUCTS).map(([productId, record]) =>
    productToItem(productId, record),
  );
}

function buildCouponItems() {
  return Object.entries(SEED_COUPONS).map(([couponCode, record]) =>
    couponToItem(couponCode, record),
  );
}

async function writeChunk(client, tableName, chunk) {
  let pending = chunk.map((item) => ({ PutRequest: { Item: item } }));
  for (let attempt = 1; attempt <= MAX_WRITE_ATTEMPTS; attempt += 1) {
    const response = await client.send(
      new BatchWriteItemCommand({ RequestItems: { [tableName]: pending } }),
    );
    const unprocessed = response.UnprocessedItems?.[tableName] ?? [];
    if (unprocessed.length === 0) {
      return;
    }
    pending = unprocessed;
    if (attempt === MAX_WRITE_ATTEMPTS) {
      throw new Error(
        `Failed to write chunk to ${tableName} after ${MAX_WRITE_ATTEMPTS} attempts`,
      );
    }
  }
}

async function writeTable(client, tableName, items) {
  for (let index = 0; index < items.length; index += CHUNK_SIZE) {
    await writeChunk(client, tableName, items.slice(index, index + CHUNK_SIZE));
  }
}

async function main() {
  const client = new DynamoDBClient({
    endpoint: process.env.DYNAMODB_LOCAL_ENDPOINT ?? "http://dynamodb-local:8000",
    region: process.env.AWS_REGION ?? "us-east-1",
    credentials: {
      accessKeyId: process.env.AWS_ACCESS_KEY_ID ?? "local",
      secretAccessKey: process.env.AWS_SECRET_ACCESS_KEY ?? "local",
    },
  });
  try {
    await createTablesWithRetry(client);
    const productItems = buildProductItems();
    const couponItems = buildCouponItems();
    await writeTable(client, PRODUCT_CATALOG_TABLE, productItems);
    await writeTable(client, COUPONS_TABLE, couponItems);
    console.log(`${PRODUCT_CATALOG_TABLE}: ${productItems.length} items`);
    console.log(`${COUPONS_TABLE}: ${couponItems.length} items`);
    console.log(`total: ${productItems.length + couponItems.length} items`);
  } finally {
    client.destroy();
  }
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
