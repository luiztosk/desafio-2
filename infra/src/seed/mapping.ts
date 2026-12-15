import { createHash } from 'node:crypto';
import type { AttributeValue } from '@aws-sdk/client-dynamodb';

export interface ProductRecord {
  name: string;
  brand: string;
  prices_by_store: Record<string, number>;
  weight_kg: number;
  category: string;
  keywords?: string[];
}

export interface CouponRecord {
  store: string;
  discount_pct: number;
  first_purchase_only: boolean;
  min_total_brl: number;
  category: string | null;
}

function formatNumber(value: number): string {
  return value.toFixed(2);
}

export function productToItem(
  productId: string,
  record: ProductRecord,
): Record<string, AttributeValue> {
  const item: Record<string, AttributeValue> = {
    product_id: { S: productId },
    name: { S: record.name },
    brand: { S: record.brand },
    prices_by_store: {
      M: Object.fromEntries(
        Object.entries(record.prices_by_store).map(([store, price]) => [
          store,
          { N: formatNumber(price) },
        ]),
      ),
    },
    weight_kg: { N: formatNumber(record.weight_kg) },
    category: { S: record.category },
  };
  if (record.keywords !== undefined && record.keywords.length > 0) {
    item.keywords = { SS: [...record.keywords] };
  }
  return item;
}

export function couponToItem(
  couponCode: string,
  record: CouponRecord,
): Record<string, AttributeValue> {
  const item: Record<string, AttributeValue> = {
    coupon_code: { S: couponCode },
    store: { S: record.store },
    discount_pct: { N: formatNumber(record.discount_pct) },
    first_purchase_only: { BOOL: record.first_purchase_only },
    min_total_brl: { N: formatNumber(record.min_total_brl) },
  };
  if (record.category !== null) {
    item.category = { S: record.category };
  }
  return item;
}

function canonicalStringify(value: unknown): string {
  if (value === null) {
    return 'null';
  }
  if (Array.isArray(value)) {
    return `[${value.map((entry) => canonicalStringify(entry)).join(',')}]`;
  }
  if (typeof value === 'object') {
    const record = value as Record<string, unknown>;
    const keys = Object.keys(record).sort();
    const entries = keys.map(
      (key) => `${JSON.stringify(key)}:${canonicalStringify(record[key])}`,
    );
    return `{${entries.join(',')}}`;
  }
  return JSON.stringify(value);
}

export function seedBundleSha256(
  products: Record<string, ProductRecord>,
  coupons: Record<string, CouponRecord>,
): string {
  const productItems = Object.keys(products)
    .sort()
    .map((productId) => productToItem(productId, products[productId]));
  const couponItems = Object.keys(coupons)
    .sort()
    .map((couponCode) => couponToItem(couponCode, coupons[couponCode]));
  const payload = canonicalStringify({ coupons: couponItems, products: productItems });
  return createHash('sha256').update(payload, 'utf8').digest('hex');
}
