import { BatchWriteItemCommand, DynamoDBClient } from '@aws-sdk/client-dynamodb';
import type { AttributeValue, WriteRequest } from '@aws-sdk/client-dynamodb';
import { couponToItem, productToItem } from './mapping';
import { SEED_COUPONS, SEED_PRODUCTS } from './snapshot';

const PRODUCT_CATALOG_TABLE = process.env.PRODUCT_CATALOG_TABLE ?? 'product-catalog';
const COUPONS_TABLE = process.env.COUPONS_TABLE ?? 'coupons';
const CHUNK_SIZE = 25;
const MAX_ATTEMPTS = 5;

function buildProductItems(): Record<string, AttributeValue>[] {
  return Object.entries(SEED_PRODUCTS).map(([productId, record]) =>
    productToItem(productId, record),
  );
}

function buildCouponItems(): Record<string, AttributeValue>[] {
  return Object.entries(SEED_COUPONS).map(([couponCode, record]) =>
    couponToItem(couponCode, record),
  );
}

async function writeChunk(
  client: DynamoDBClient,
  tableName: string,
  chunk: Record<string, AttributeValue>[],
): Promise<void> {
  let pending: WriteRequest[] = chunk.map((item) => ({ PutRequest: { Item: item } }));
  for (let attempt = 1; attempt <= MAX_ATTEMPTS; attempt += 1) {
    const response = await client.send(
      new BatchWriteItemCommand({ RequestItems: { [tableName]: pending } }),
    );
    const unprocessed = response.UnprocessedItems?.[tableName] ?? [];
    if (unprocessed.length === 0) {
      return;
    }
    pending = unprocessed;
    if (attempt === MAX_ATTEMPTS) {
      throw new Error(
        `Failed to write chunk to ${tableName} after ${MAX_ATTEMPTS} attempts`,
      );
    }
  }
}

async function writeTable(
  client: DynamoDBClient,
  tableName: string,
  items: Record<string, AttributeValue>[],
): Promise<void> {
  for (let index = 0; index < items.length; index += CHUNK_SIZE) {
    await writeChunk(client, tableName, items.slice(index, index + CHUNK_SIZE));
  }
}

async function main(): Promise<void> {
  const productItems = buildProductItems();
  const couponItems = buildCouponItems();

  if (process.argv.includes('--dry-run')) {
    console.log(`${PRODUCT_CATALOG_TABLE}: ${productItems.length} items`);
    console.log(`${COUPONS_TABLE}: ${couponItems.length} items`);
    console.log(`total: ${productItems.length + couponItems.length} items`);
    return;
  }

  const client = new DynamoDBClient({});
  await writeTable(client, PRODUCT_CATALOG_TABLE, productItems);
  await writeTable(client, COUPONS_TABLE, couponItems);
}

main().catch((error: unknown) => {
  console.error(error);
  process.exit(1);
});
