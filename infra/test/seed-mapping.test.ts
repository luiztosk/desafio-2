import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import {
  couponToItem,
  productToItem,
  seedBundleSha256,
  type CouponRecord,
  type ProductRecord,
} from '../src/seed/mapping';
import { SEED_COUPONS, SEED_PRODUCTS } from '../src/seed/snapshot';

const PINNED_SEED_BUNDLE_SHA256 =
  '176d3dca828f0432a9449b707c9f8e8d46c458b4a4883d5c907f627743513161';
// Hash pins for synthetic fixtures below, computed by running the current
// (pre-hardening) implementation — not guessed. Empty maps hash the
// canonical payload {"coupons":[],"products":[]}.
const EMPTY_SEED_BUNDLE_SHA256 =
  'b5982910e93e5940b5ee466e1e997c52e7dcb9ce7401512819c0217ebad44691';
const SYNTH_PRODUCT_ONLY_SHA256 =
  'f5542b55555396bfd5dc96959acc0427e8bc0802821451cddd751c95de588699';
const SYNTH_COUPON_ONLY_SHA256 =
  'fc6c9e35a57548fc43517822dc118e8bc2efee25b7bcb67998413e5253e78c84';
const SYNTH_MIXED_SHA256 =
  '1cdabdca1ef5364e226bfdce2ec7376c90ff81954f6682bed4a5f696c7ea3c49';
const SYNTH_EXOTIC_SHA256 =
  '1a2f5cbed8376f3519d2b613976ce595cf22587e8a216d32a25a7dc02c85ed84';
const TWO_DECIMAL = /^-?\d+\.\d{2}$/;
const ALLOWED_STORES = new Set(['china_store', 'libre_store', 'mara_stores']);
const ALLOWED_CATEGORIES = new Set([
  'electronics',
  'hardware',
  'furniture',
  'software',
]);
const COUPONS_WITHOUT_CATEGORY = ['PRIMEIRA30', 'DESCONTO20', 'BLACK20'];

function mappedProducts() {
  return Object.entries(SEED_PRODUCTS).map(([productId, record]) =>
    productToItem(productId, record),
  );
}

function mappedCoupons() {
  return Object.entries(SEED_COUPONS).map(([couponCode, record]) =>
    couponToItem(couponCode, record),
  );
}

function containsNullType(value: unknown): boolean {
  if (Array.isArray(value)) {
    return value.some((entry) => containsNullType(entry));
  }
  if (value !== null && typeof value === 'object') {
    return Object.entries(value).some(
      ([key, entry]) => key === 'NULL' || containsNullType(entry),
    );
  }
  return false;
}

// Synthetic fixtures: every field carries a distinct value so that a mutant
// swapping, dropping, renaming or hardcoding any single field changes the
// expected item. Stores are deliberately not in sorted order (the snapshot
// stores all happen to be sorted, unique, non-empty and closed-set, so
// sort/dedup/filter/omit-empty mutants survive snapshot-only tests).
function syntheticProduct(overrides: Partial<ProductRecord> = {}): ProductRecord {
  return {
    name: 'Synthetic Name',
    brand: 'SyntheticBrand',
    price_brl: 1,
    weight_kg: 0.1,
    category: 'furniture',
    stores: ['mara_stores', 'china_store'],
    ...overrides,
  };
}

function syntheticCoupon(overrides: Partial<CouponRecord> = {}): CouponRecord {
  return {
    store: 'synth_store',
    discount_pct: 7.5,
    first_purchase_only: false,
    min_total_brl: 250,
    category: 'hardware',
    ...overrides,
  };
}

describe('seed counts and partition keys', () => {
  it('pins 104 products and 10 coupons with duplicate-free partition keys', () => {
    assert.equal(Object.keys(SEED_PRODUCTS).length, 104);
    assert.equal(Object.keys(SEED_COUPONS).length, 10);

    const productIds = mappedProducts().map((item) => item.product_id.S);
    const couponCodes = mappedCoupons().map((item) => item.coupon_code.S);
    assert.equal(new Set(productIds).size, 104);
    assert.equal(new Set(couponCodes).size, 10);
  });
});

describe('productToItem', () => {
  it('injects the dict key as product_id with the exact attribute set', () => {
    const sample = productToItem('prod_1001el482', SEED_PRODUCTS.prod_1001el482);
    assert.deepEqual(Object.keys(sample).sort(), [
      'brand',
      'category',
      'name',
      'price_brl',
      'product_id',
      'stores',
      'weight_kg',
    ]);
    assert.deepEqual(sample.product_id, { S: 'prod_1001el482' });
    assert.deepEqual(sample.name, {
      S: 'Sony PlayStation 5 Slim Digital 825GB',
    });
    assert.deepEqual(sample.brand, { S: 'Sony' });
    assert.deepEqual(sample.category, { S: 'electronics' });

    const legacy = productToItem('fone-xyz', SEED_PRODUCTS['fone-xyz']);
    assert.deepEqual(legacy.product_id, { S: 'fone-xyz' });
    assert.deepEqual(legacy.name, { S: 'Fone XYZ' });
    assert.deepEqual(legacy.brand, { S: 'XYZ' });
    assert.deepEqual(legacy.category, { S: 'electronics' });
  });

  it('renders every numeric field with exactly two decimals', () => {
    for (const item of mappedProducts()) {
      assert.match(item.price_brl.N ?? '', TWO_DECIMAL);
      assert.match(item.weight_kg.N ?? '', TWO_DECIMAL);
    }
    for (const item of mappedCoupons()) {
      assert.match(item.discount_pct.N ?? '', TWO_DECIMAL);
      assert.match(item.min_total_brl.N ?? '', TWO_DECIMAL);
    }

    const sample = productToItem('prod_1001el482', SEED_PRODUCTS.prod_1001el482);
    assert.deepEqual(sample.price_brl, { N: '4500.00' });
    assert.deepEqual(
      productToItem('prod_3001fu562', SEED_PRODUCTS.prod_3001fu562).weight_kg,
      { N: '28.00' },
    );
    assert.deepEqual(
      productToItem('prod_2003hw286', SEED_PRODUCTS.prod_2003hw286).weight_kg,
      { N: '0.05' },
    );
    assert.deepEqual(
      productToItem('prod_2005hw904', SEED_PRODUCTS.prod_2005hw904).weight_kg,
      { N: '0.09' },
    );
    assert.deepEqual(
      productToItem('prod_2019hw3h8', SEED_PRODUCTS.prod_2019hw3h8).weight_kg,
      { N: '0.35' },
    );
    assert.deepEqual(
      productToItem('fone-abc', SEED_PRODUCTS['fone-abc']).price_brl,
      { N: '150.00' },
    );
  });

  it('preserves snapshot store order within the allowed store set', () => {
    const sample = productToItem('prod_1001el482', SEED_PRODUCTS.prod_1001el482);
    assert.deepEqual(sample.stores, {
      L: [{ S: 'china_store' }, { S: 'libre_store' }, { S: 'mara_stores' }],
    });

    for (const [productId, record] of Object.entries(SEED_PRODUCTS)) {
      const item = productToItem(productId, record);
      const stores = (item.stores.L ?? []).map((entry) => entry.S);
      assert.deepEqual(stores, record.stores);
      for (const store of stores) {
        assert.ok(store !== undefined && ALLOWED_STORES.has(store));
      }
    }
  });

  it('uses only the closed category set across all products', () => {
    const categories = new Set(
      Object.values(SEED_PRODUCTS).map((record) => record.category),
    );
    assert.deepEqual([...categories].sort(), [...ALLOWED_CATEGORIES].sort());
    for (const item of mappedProducts()) {
      assert.ok(ALLOWED_CATEGORIES.has(item.category.S ?? ''));
    }
  });

  it('maps a synthetic record field-by-field with two-decimal numbers (no swaps or hardcoding)', () => {
    // price 1 -> "1.00" and weight 0.1 -> "0.10" kill String(value),
    // toFixed(0)/(1)/(3) and trailing-zero-stripping mutants; every field
    // value is distinct, so any field swap or hardcoded value fails.
    assert.deepEqual(productToItem('synth-id-001', syntheticProduct()), {
      product_id: { S: 'synth-id-001' },
      name: { S: 'Synthetic Name' },
      brand: { S: 'SyntheticBrand' },
      price_brl: { N: '1.00' },
      weight_kg: { N: '0.10' },
      category: { S: 'furniture' },
      stores: { L: [{ S: 'mara_stores' }, { S: 'china_store' }] },
    });
    assert.deepEqual(
      productToItem('synth-id-002', syntheticProduct({ weight_kg: 28 })).weight_kg,
      { N: '28.00' },
    );
  });

  it('preserves store order, duplicates and unknown ids, and keeps empty stores as {L: []}', () => {
    // Snapshot stores are all sorted/unique/closed-set/non-empty, so
    // mutants that sort, dedup, filter to the closed set, keep only the
    // first entry, or omit the attribute when empty need synthetics.
    const item = productToItem(
      'synth-stores',
      syntheticProduct({
        stores: ['mara_stores', 'synthetic_store', 'china_store', 'mara_stores'],
      }),
    );
    assert.deepEqual(item.stores, {
      L: [
        { S: 'mara_stores' },
        { S: 'synthetic_store' },
        { S: 'china_store' },
        { S: 'mara_stores' },
      ],
    });

    const empty = productToItem('synth-empty', syntheticProduct({ stores: [] }));
    assert.deepEqual(empty.stores, { L: [] });
    assert.deepEqual(Object.keys(empty).sort(), [
      'brand',
      'category',
      'name',
      'price_brl',
      'product_id',
      'stores',
      'weight_kg',
    ]);
  });
});

describe('couponToItem', () => {
  it('injects the dict key as coupon_code for all 10 coupons', () => {
    for (const [couponCode, record] of Object.entries(SEED_COUPONS)) {
      assert.deepEqual(couponToItem(couponCode, record).coupon_code, {
        S: couponCode,
      });
    }
  });

  it('includes category only when non-null and never emits NULL', () => {
    const withCategory = couponToItem('ELETRO10', SEED_COUPONS.ELETRO10);
    assert.deepEqual(Object.keys(withCategory).sort(), [
      'category',
      'coupon_code',
      'discount_pct',
      'first_purchase_only',
      'min_total_brl',
      'store',
    ]);
    assert.deepEqual(withCategory.category, { S: 'electronics' });

    for (const couponCode of COUPONS_WITHOUT_CATEGORY) {
      const item = couponToItem(couponCode, SEED_COUPONS[couponCode]);
      assert.equal('category' in item, false);
      assert.deepEqual(Object.keys(item).sort(), [
        'coupon_code',
        'discount_pct',
        'first_purchase_only',
        'min_total_brl',
        'store',
      ]);
    }
    for (const item of mappedCoupons()) {
      assert.equal(containsNullType(item), false);
    }
  });

  it('pins BOOL values and numeric rendering', () => {
    assert.deepEqual(couponToItem('PRIMEIRA30', SEED_COUPONS.PRIMEIRA30).first_purchase_only, {
      BOOL: true,
    });
    assert.deepEqual(couponToItem('DESCONTO20', SEED_COUPONS.DESCONTO20).first_purchase_only, {
      BOOL: false,
    });
    assert.deepEqual(couponToItem('ELETRO10', SEED_COUPONS.ELETRO10).discount_pct, {
      N: '10.00',
    });
    assert.deepEqual(couponToItem('PRIMEIRA30', SEED_COUPONS.PRIMEIRA30).min_total_brl, {
      N: '100.00',
    });
  });

  it('uses only the closed category set for coupons when present', () => {
    const categories = new Set(
      Object.values(SEED_COUPONS)
        .map((record) => record.category)
        .filter((category): category is string => category !== null),
    );
    assert.deepEqual([...categories].sort(), [...ALLOWED_CATEGORIES].sort());
  });

  it('maps a synthetic coupon field-by-field (discount/min not swapped, code from arg)', () => {
    // discount 7.5 -> "7.50" vs min 250 -> "250.00": swapped fields,
    // String(value)/toFixed(0|1|3), code-from-store and hardcoded
    // category mutants all change this exact item.
    assert.deepEqual(
      couponToItem('SYNTH7', syntheticCoupon({ first_purchase_only: true })),
      {
        coupon_code: { S: 'SYNTH7' },
        store: { S: 'synth_store' },
        discount_pct: { N: '7.50' },
        first_purchase_only: { BOOL: true },
        min_total_brl: { N: '250.00' },
        category: { S: 'hardware' },
      },
    );
  });

  it('includes empty-string category, omits null category, and keeps synthetic BOOL false', () => {
    // A truthiness mutant (`if (record.category)`) survives the snapshot
    // (non-null categories are all non-empty); only '' separates it from
    // the spec rule "include iff !== null".
    const emptyCategory = couponToItem(
      'SYNTHEMPTY',
      syntheticCoupon({ category: '', first_purchase_only: false }),
    );
    assert.deepEqual(emptyCategory.category, { S: '' });
    assert.deepEqual(emptyCategory.first_purchase_only, { BOOL: false });
    assert.deepEqual(Object.keys(emptyCategory).sort(), [
      'category',
      'coupon_code',
      'discount_pct',
      'first_purchase_only',
      'min_total_brl',
      'store',
    ]);

    const nullCategory = couponToItem(
      'SYNTHNULL',
      syntheticCoupon({ category: null, first_purchase_only: true }),
    );
    assert.equal('category' in nullCategory, false);
    assert.equal(containsNullType(nullCategory), false);
    assert.deepEqual(nullCategory.first_purchase_only, { BOOL: true });
  });
});

describe('snapshot fidelity', () => {
  it('survives the apostrophe in product names byte-exactly', () => {
    assert.equal(
      SEED_PRODUCTS.prod_4005so418.name,
      "Marvel's Spider-Man 2 - PlayStation 5",
    );
  });
});

describe('seedBundleSha256', () => {
  it('equals the pinned hex sentinel for the current snapshot', () => {
    const hash = seedBundleSha256(SEED_PRODUCTS, SEED_COUPONS);
    assert.match(hash, /^[0-9a-f]{64}$/);
    assert.equal(hash, PINNED_SEED_BUNDLE_SHA256);
  });

  it('is insertion-order independent for product and coupon keys', () => {
    const productB = syntheticProduct({ name: 'B Prod', price_brl: 2 });
    const productA = syntheticProduct();
    const couponY = syntheticCoupon({ store: 'y_store', discount_pct: 9 });
    const couponX = syntheticCoupon();

    const forward = seedBundleSha256(
      { 'synth-prod-a': productA, 'synth-prod-b': productB },
      { SYNTHX: couponX, SYNTHY: couponY },
    );
    const reversedInsertion = seedBundleSha256(
      { 'synth-prod-b': productB, 'synth-prod-a': productA },
      { SYNTHY: couponY, SYNTHX: couponX },
    );
    assert.equal(reversedInsertion, forward);

    // Record field order must not matter either (mappers read by name).
    const scrambledProduct: ProductRecord = {
      stores: ['mara_stores', 'china_store'],
      category: 'furniture',
      weight_kg: 0.1,
      price_brl: 1,
      brand: 'SyntheticBrand',
      name: 'Synthetic Name',
    };
    assert.equal(
      seedBundleSha256({ 'synth-prod-a': scrambledProduct }, {}),
      seedBundleSha256({ 'synth-prod-a': syntheticProduct() }, {}),
    );
  });

  it('pins exact hashes for empty, product-only, coupon-only and mixed synthetic bundles', () => {
    // Asymmetry matters: with both sides empty or equal, a mutant swapping
    // the payload `products`/`coupons` keys (or dropping one side) could
    // produce the same string. These pins also kill descending-sort,
    // canonical key-sort removal/reversal, separator/quoting changes and
    // hash algorithm/encoding/digest mutants, because any payload change
    // changes the pinned hex. The product fixtures carry stores in
    // non-sorted order, so sorting lists inside canonicalStringify (which
    // leaves the all-sorted snapshot unchanged) is killed here too.
    assert.equal(seedBundleSha256({}, {}), EMPTY_SEED_BUNDLE_SHA256);
    assert.equal(
      seedBundleSha256({ 'synth-prod-a': syntheticProduct() }, {}),
      SYNTH_PRODUCT_ONLY_SHA256,
    );
    assert.equal(
      seedBundleSha256({}, { SYNTH7: syntheticCoupon() }),
      SYNTH_COUPON_ONLY_SHA256,
    );
    assert.equal(
      seedBundleSha256(
        {
          'synth-prod-a': syntheticProduct(),
          'synth-prod-b': syntheticProduct({ name: 'B Prod', price_brl: 2 }),
        },
        {
          SYNTHX: syntheticCoupon(),
          SYNTHY: syntheticCoupon({ store: 'y_store', discount_pct: 9 }),
        },
      ),
      SYNTH_MIXED_SHA256,
    );
  });

  it('pins exact hash for mixed-case/punctuation ids and non-ASCII quoted names', () => {
    // Codepoint (default) sort orders 'Synth1' < 'synth-1' < 'synth_1';
    // a localeCompare sort orders them differently, but coincides with
    // codepoint order on every snapshot id. The non-ASCII name with
    // double quotes likewise separates utf8/JSON.stringify encoding from
    // latin1/ascii hashing or unescaped raw quoting, which coincide on
    // the all-ASCII snapshot (apostrophes aside).
    assert.equal(
      seedBundleSha256(
        {
          synth_1: syntheticProduct({ name: 'Underscore' }),
          Synth1: syntheticProduct({ name: 'Upper' }),
          'synth-1': syntheticProduct({ name: 'Café "quoted"' }),
        },
        {},
      ),
      SYNTH_EXOTIC_SHA256,
    );
  });

  it('changes hash when store order, duplicate stores, price, category presence or BOOL changes', () => {
    const baseProducts = { 'synth-prod-a': syntheticProduct() };
    const baseCoupons = { SYNTH7: syntheticCoupon() };
    const base = seedBundleSha256(baseProducts, baseCoupons);

    const variants: Array<[string, Record<string, ProductRecord>, Record<string, CouponRecord>]> = [
      [
        'store order reversed',
        { 'synth-prod-a': syntheticProduct({ stores: ['china_store', 'mara_stores'] }) },
        baseCoupons,
      ],
      [
        'price changed',
        { 'synth-prod-a': syntheticProduct({ price_brl: 2 }) },
        baseCoupons,
      ],
      [
        'category omitted instead of present',
        baseProducts,
        { SYNTH7: syntheticCoupon({ category: null }) },
      ],
      [
        'BOOL flipped',
        baseProducts,
        { SYNTH7: syntheticCoupon({ first_purchase_only: true }) },
      ],
      [
        'discount changed',
        baseProducts,
        { SYNTH7: syntheticCoupon({ discount_pct: 8 }) },
      ],
    ];
    for (const [label, products, coupons] of variants) {
      assert.notEqual(seedBundleSha256(products, coupons), base, label);
    }

    // Duplicate-store sensitivity (a dedup mutant in the hash path would
    // make these two bundles collide).
    const withDuplicate = seedBundleSha256(
      { 'synth-prod-a': syntheticProduct({ stores: ['china_store', 'china_store'] }) },
      {},
    );
    const withoutDuplicate = seedBundleSha256(
      { 'synth-prod-a': syntheticProduct({ stores: ['china_store'] }) },
      {},
    );
    assert.notEqual(withDuplicate, withoutDuplicate);
  });
});
