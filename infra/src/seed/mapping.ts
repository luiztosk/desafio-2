import { createHash } from 'node:crypto';
import type { AttributeValue } from '@aws-sdk/client-dynamodb';

export interface ProductRecord {
  name: string;
  brand: string;
  price_brl: number;
  weight_kg: number;
  category: string;
  stores: string[];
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
  return {
    product_id: { S: productId },
    name: { S: record.name },
    brand: { S: record.brand },
    price_brl: { N: formatNumber(record.price_brl) },
    weight_kg: { N: formatNumber(record.weight_kg) },
    category: { S: record.category },
    stores: { L: record.stores.map((store) => ({ S: store })) },
  };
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
