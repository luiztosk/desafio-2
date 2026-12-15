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
  'd1111210fc34ef4f7d5b31e81f73a4978ef515bb8275d5fa83d3087af7a2d7c9';
// Hash pins for synthetic fixtures below, computed by running the current
// implementation — not guessed. Empty maps hash the
// canonical payload {"coupons":[],"products":[]}.
const EMPTY_SEED_BUNDLE_SHA256 =
  'b5982910e93e5940b5ee466e1e997c52e7dcb9ce7401512819c0217ebad44691';
const SYNTH_PRODUCT_ONLY_SHA256 =
  'a42203cd47c74f606a7a34dc96e37f597a08399c77e655ad87f672b2ff3b05d5';
const SYNTH_COUPON_ONLY_SHA256 =
  'fc6c9e35a57548fc43517822dc118e8bc2efee25b7bcb67998413e5253e78c84';
const SYNTH_MIXED_SHA256 =
  '82401d3e7314c2ee18bf1c15a0bc10f9127c560d245927854b701f907de0c215';
const SYNTH_EXOTIC_SHA256 =
  'e493d8f066014da203c422432b91812327ee9cb7bbf03a15706267b00d23e9a0';
const TWO_DECIMAL = /^-?\d+\.\d{2}$/;
const ALLOWED_STORES = new Set(['china_store', 'libre_store', 'mara_stores']);
const ALLOWED_CATEGORIES = new Set([
  'electronics',
  'hardware',
  'furniture',
  'software',
  'phones',
  'audio',
  'gaming_pc',
  'smart_home',
  'accessories',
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
// expected item. Price-map entries are deliberately not in sorted order
// (the snapshot entries all happen to be in canonical order, so sort/omit
// mutants survive snapshot-only tests).
function syntheticProduct(overrides: Partial<ProductRecord> = {}): ProductRecord {
  return {
    name: 'Synthetic Name',
    brand: 'SyntheticBrand',
    prices_by_store: { mara_stores: 1, china_store: 2 },
    weight_kg: 0.1,
    category: 'furniture',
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
  it('pins 264 products and 13 coupons with duplicate-free partition keys', () => {
    assert.equal(Object.keys(SEED_PRODUCTS).length, 264);
    assert.equal(Object.keys(SEED_COUPONS).length, 13);

    const productIds = mappedProducts().map((item) => item.product_id.S);
    const couponCodes = mappedCoupons().map((item) => item.coupon_code.S);
    assert.equal(new Set(productIds).size, 264);
    assert.equal(new Set(couponCodes).size, 13);
  });
});

describe('productToItem', () => {
  it('injects the dict key as product_id with the exact attribute set', () => {
    const sample = productToItem('prod_1001el482', SEED_PRODUCTS.prod_1001el482);
    assert.deepEqual(Object.keys(sample).sort(), [
      'brand',
      'category',
      'keywords',
      'name',
      'prices_by_store',
      'product_id',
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
      const prices = item.prices_by_store.M ?? {};
      for (const price of Object.values(prices)) {
        assert.match(price.N ?? '', TWO_DECIMAL);
      }
      assert.match(item.weight_kg.N ?? '', TWO_DECIMAL);
    }
    for (const item of mappedCoupons()) {
      assert.match(item.discount_pct.N ?? '', TWO_DECIMAL);
      assert.match(item.min_total_brl.N ?? '', TWO_DECIMAL);
    }

    const sample = productToItem('prod_1001el482', SEED_PRODUCTS.prod_1001el482);
    assert.deepEqual(sample.prices_by_store, {
      M: {
        china_store: { N: '4876.85' },
        libre_store: { N: '4444.74' },
        mara_stores: { N: '4037.71' },
      },
    });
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
      productToItem('fone-abc', SEED_PRODUCTS['fone-abc']).prices_by_store.M
        ?.mara_stores,
      { N: '125.04' },
    );
    assert.deepEqual(
      productToItem('fone-xyz', SEED_PRODUCTS['fone-xyz']).prices_by_store.M
        ?.libre_store,
      { N: '182.01' },
    );
  });

  it('preserves snapshot price-map key order within the allowed store set', () => {
    const sample = productToItem('prod_1001el482', SEED_PRODUCTS.prod_1001el482);
    assert.deepEqual(sample.prices_by_store, {
      M: {
        china_store: { N: '4876.85' },
        libre_store: { N: '4444.74' },
        mara_stores: { N: '4037.71' },
      },
    });
    // deepEqual ignores object key order, so pin insertion order explicitly.
    assert.deepEqual(Object.keys(sample.prices_by_store.M ?? {}), [
      'china_store',
      'libre_store',
      'mara_stores',
    ]);

    for (const [productId, record] of Object.entries(SEED_PRODUCTS)) {
      const item = productToItem(productId, record);
      const stores = Object.keys(item.prices_by_store.M ?? {});
      assert.deepEqual(stores, Object.keys(record.prices_by_store));
      assert.ok(stores.length > 0);
      for (const store of stores) {
        assert.ok(ALLOWED_STORES.has(store));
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
    // mara price 1 -> "1.00" vs china price 2 -> "2.00" and weight 0.1 ->
    // "0.10" kill String(value), toFixed(0)/(1)/(3), trailing-zero-stripping
    // and per-store swap mutants; every field value is distinct, so any
    // field swap or hardcoded value fails.
    const syntheticItem = productToItem('synth-id-001', syntheticProduct());
    assert.deepEqual(syntheticItem, {
      product_id: { S: 'synth-id-001' },
      name: { S: 'Synthetic Name' },
      brand: { S: 'SyntheticBrand' },
      prices_by_store: {
        M: {
          mara_stores: { N: '1.00' },
          china_store: { N: '2.00' },
        },
      },
      weight_kg: { N: '0.10' },
      category: { S: 'furniture' },
    });
    assert.deepEqual(Object.keys(syntheticItem.prices_by_store.M ?? {}), [
      'mara_stores',
      'china_store',
    ]);
    assert.deepEqual(
      productToItem('synth-id-002', syntheticProduct({ weight_kg: 28 })).weight_kg,
      { N: '28.00' },
    );
  });

  it('preserves price-map key order and unknown ids, and keeps empty prices as {M: {}}', () => {
    // Snapshot price maps are all in canonical order with closed-set keys,
    // so mutants that sort keys, filter to the closed set, keep only the
    // first entry, or omit the attribute when empty need synthetics.
    const item = productToItem(
      'synth-stores',
      syntheticProduct({
        prices_by_store: { mara_stores: 3, synthetic_store: 4, china_store: 5 },
      }),
    );
    assert.deepEqual(item.prices_by_store, {
      M: {
        mara_stores: { N: '3.00' },
        synthetic_store: { N: '4.00' },
        china_store: { N: '5.00' },
      },
    });
    assert.deepEqual(Object.keys(item.prices_by_store.M ?? {}), [
      'mara_stores',
      'synthetic_store',
      'china_store',
    ]);

    const empty = productToItem(
      'synth-empty',
      syntheticProduct({ prices_by_store: {} }),
    );
    assert.deepEqual(empty.prices_by_store, { M: {} });
    assert.deepEqual(Object.keys(empty).sort(), [
      'brand',
      'category',
      'name',
      'prices_by_store',
      'product_id',
      'weight_kg',
    ]);
  });

  it('maps non-empty keywords to SS in given order as a copied array', () => {
    // Distinct, unsorted values in this order kill mutants that sort,
    // deduplicate via insertion loss, emit SL/NS instead of SS, or alias
    // the record array instead of copying it.
    const record = syntheticProduct({ keywords: ['zeta kw', 'alpha kw'] });
    const item = productToItem('synth-keywords', record);
    assert.deepEqual(item.keywords, { SS: ['zeta kw', 'alpha kw'] });
    assert.deepEqual(item, {
      product_id: { S: 'synth-keywords' },
      name: { S: 'Synthetic Name' },
      brand: { S: 'SyntheticBrand' },
      prices_by_store: {
        M: {
          mara_stores: { N: '1.00' },
          china_store: { N: '2.00' },
        },
      },
      weight_kg: { N: '0.10' },
      category: { S: 'furniture' },
      keywords: { SS: ['zeta kw', 'alpha kw'] },
    });
    assert.notStrictEqual(item.keywords?.SS, record.keywords);
    item.keywords?.SS?.push('mutant kw');
    assert.deepEqual(record.keywords, ['zeta kw', 'alpha kw']);
  });

  it('omits the keywords attribute when keywords are absent or empty', () => {
    // DynamoDB SS rejects empty sets, so both absent and [] must omit the
    // attribute entirely (legacy 6-key item), never emit { SS: [] }.
    const legacyKeys = [
      'brand',
      'category',
      'name',
      'prices_by_store',
      'product_id',
      'weight_kg',
    ];

    const absent = productToItem('synth-no-keywords', syntheticProduct());
    assert.equal('keywords' in absent, false);
    assert.deepEqual(Object.keys(absent).sort(), legacyKeys);

    const empty = productToItem(
      'synth-empty-keywords',
      syntheticProduct({ keywords: [] }),
    );
    assert.equal('keywords' in empty, false);
    assert.deepEqual(Object.keys(empty).sort(), legacyKeys);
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
    // Coupon categories are a pinned subset of ALLOWED_CATEGORIES
    // (gaming_pc/accessories have no coupons in the current snapshot).
    assert.deepEqual(
      [...categories].sort(),
      [
        'audio',
        'electronics',
        'furniture',
        'hardware',
        'phones',
        'smart_home',
        'software',
      ],
    );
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
    const productB = syntheticProduct({
      name: 'B Prod',
      prices_by_store: { mara_stores: 3, china_store: 2 },
    });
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
      prices_by_store: { mara_stores: 1, china_store: 2 },
      category: 'furniture',
      weight_kg: 0.1,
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
    // changes the pinned hex. The product fixtures carry price-map entries
    // in non-sorted order (mara before china), so a mutant sorting map keys
    // inside the mapper — which leaves the canonically ordered snapshot
    // unchanged — is killed here too.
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
          'synth-prod-b': syntheticProduct({
            name: 'B Prod',
            prices_by_store: { mara_stores: 3, china_store: 2 },
          }),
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

  it('changes hash when a per-store price changes, category presence or BOOL changes', () => {
    const baseProducts = { 'synth-prod-a': syntheticProduct() };
    const baseCoupons = { SYNTH7: syntheticCoupon() };
    const base = seedBundleSha256(baseProducts, baseCoupons);

    const variants: Array<[string, Record<string, ProductRecord>, Record<string, CouponRecord>]> = [
      [
        'one store price changed (mara)',
        {
          'synth-prod-a': syntheticProduct({
            prices_by_store: { mara_stores: 9, china_store: 2 },
          }),
        },
        baseCoupons,
      ],
      [
        'one store price changed (china) only',
        {
          'synth-prod-a': syntheticProduct({
            prices_by_store: { mara_stores: 1, china_store: 9 },
          }),
        },
        baseCoupons,
      ],
      [
        'store price entry dropped',
        {
          'synth-prod-a': syntheticProduct({
            prices_by_store: { mara_stores: 1 },
          }),
        },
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

    // Per-store price sensitivity: swapping the two store prices must not
    // collide with the base bundle (a mutant reading only one store's
    // price into a scalar would make these collide).
    const swapped = seedBundleSha256(
      {
        'synth-prod-a': syntheticProduct({
          prices_by_store: { mara_stores: 2, china_store: 1 },
        }),
      },
      {},
    );
    const unswapped = seedBundleSha256(
      { 'synth-prod-a': syntheticProduct() },
      {},
    );
    assert.notEqual(swapped, unswapped);
  });

  it('changes hash when keywords are present or changed, not when empty', () => {
    const absentHash = seedBundleSha256(
      { 'synth-prod-a': syntheticProduct() },
      {},
    );
    const presentHash = seedBundleSha256(
      {
        'synth-prod-a': syntheticProduct({
          keywords: ['zeta kw', 'alpha kw'],
        }),
      },
      {},
    );
    const emptyHash = seedBundleSha256(
      { 'synth-prod-a': syntheticProduct({ keywords: [] }) },
      {},
    );
    const changedHash = seedBundleSha256(
      {
        'synth-prod-a': syntheticProduct({
          keywords: ['zeta kw', 'alpha changed'],
        }),
      },
      {},
    );

    assert.notEqual(presentHash, absentHash);
    assert.equal(emptyHash, absentHash);
    assert.notEqual(changedHash, presentHash);
  });
});
