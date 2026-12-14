'use strict';

const crypto = require('node:crypto');

let jwksPromise = null;

function base64urlDecode(value) {
  return Buffer.from(value, 'base64url');
}

function isNonEmptyString(value) {
  return typeof value === 'string' && value.length > 0;
}

function policy(effect, principalId, event, context) {
  const result = {
    principalId,
    policyDocument: {
      Version: '2012-10-17',
      Statement: [
        {
          Action: 'execute-api:Invoke',
          Effect: effect,
          Resource: event.methodArn,
        },
      ],
    },
  };
  if (context) {
    result.context = context;
  }
  return result;
}

function deny(event) {
  return policy('Deny', 'anonymous', event);
}

function getJwks() {
  if (!jwksPromise) {
    const region = process.env.AWS_REGION;
    const poolId = process.env.COGNITO_USER_POOL_ID;
    const url = `https://cognito-idp.${region}.amazonaws.com/${poolId}/.well-known/jwks.json`;
    jwksPromise = (async () => {
      const response = await fetch(url);
      if (!response.ok) {
        throw new Error('JWKS fetch failed');
      }
      return response.json();
    })();
    // Do not cache failures forever: a later invocation may retry.
    jwksPromise.catch(() => {
      jwksPromise = null;
    });
  }
  return jwksPromise;
}

exports.handler = async (event) => {
  try {
    const token =
      event && event.queryStringParameters
        ? event.queryStringParameters.token
        : undefined;
    if (!isNonEmptyString(token)) {
      return deny(event);
    }

    const parts = token.split('.');
    if (parts.length !== 3) {
      return deny(event);
    }

    const header = JSON.parse(base64urlDecode(parts[0]).toString('utf8'));
    const payload = JSON.parse(base64urlDecode(parts[1]).toString('utf8'));

    if (!header || header.alg !== 'RS256' || !isNonEmptyString(header.kid)) {
      return deny(event);
    }

    const region = process.env.AWS_REGION;
    const poolId = process.env.COGNITO_USER_POOL_ID;
    const clientId = process.env.COGNITO_USER_POOL_CLIENT_ID;
    if (!region || !poolId || !clientId) {
      return deny(event);
    }

    const jwks = await getJwks();
    const keys = jwks && Array.isArray(jwks.keys) ? jwks.keys : [];
    const jwk = keys.find((key) => key && key.kid === header.kid);
    if (!jwk) {
      return deny(event);
    }

    const publicKey = crypto.createPublicKey({ key: jwk, format: 'jwk' });
    const verified = crypto.verify(
      'RSA-SHA256',
      Buffer.from(`${parts[0]}.${parts[1]}`),
      publicKey,
      base64urlDecode(parts[2]),
    );
    if (!verified) {
      return deny(event);
    }

    const expectedIssuer = `https://cognito-idp.${region}.amazonaws.com/${poolId}`;
    if (!payload || payload.iss !== expectedIssuer) {
      return deny(event);
    }

    const audienceOk =
      payload.aud === clientId ||
      (Array.isArray(payload.aud) && payload.aud.includes(clientId));
    if (!audienceOk) {
      return deny(event);
    }

    if (payload.token_use !== 'id') {
      return deny(event);
    }

    const nowSec = Math.floor(Date.now() / 1000);
    if (typeof payload.exp !== 'number' || !(payload.exp > nowSec)) {
      return deny(event);
    }

    if (!isNonEmptyString(payload.sub)) {
      return deny(event);
    }

    return policy('Allow', payload.sub, event, { sub: payload.sub });
  } catch (_err) {
    return deny(event);
  }
};
