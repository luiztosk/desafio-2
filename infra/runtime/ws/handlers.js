'use strict';

const {
  DynamoDBClient,
  PutItemCommand,
  DeleteItemCommand,
} = require('@aws-sdk/client-dynamodb');

let client = null;

function getClient() {
  if (!client) {
    client = new DynamoDBClient({});
  }
  return client;
}

function connectionIdOf(event) {
  return event && event.requestContext
    ? event.requestContext.connectionId
    : undefined;
}

function okEmpty() {
  return { statusCode: 200, body: '' };
}

function errorResponse(statusCode, error) {
  return { statusCode, body: JSON.stringify({ error }) };
}

function logFailure(message, err) {
  console.log(message, (err && err.name) || 'Error');
}

exports.connect = async (event) => {
  const sub =
    event && event.requestContext && event.requestContext.authorizer
      ? event.requestContext.authorizer.sub
      : undefined;
  const connectionId = connectionIdOf(event);

  if (typeof sub !== 'string' || sub.length === 0 || !connectionId) {
    return errorResponse(401, 'unauthorized');
  }

  const nowSec = Math.floor(Date.now() / 1000);
  try {
    await getClient().send(
      new PutItemCommand({
        TableName: process.env.DYNAMODB_WS_CONNECTIONS_TABLE,
        Item: {
          connection_id: { S: connectionId },
          user_id: { S: sub },
          connected_at: { N: String(nowSec) },
          expires_at: { N: String(nowSec + 9000) },
        },
      }),
    );
    return okEmpty();
  } catch (err) {
    logFailure('ws-connect put failed', err);
    return errorResponse(500, 'internal');
  }
};

exports.disconnect = async (event) => {
  const connectionId = connectionIdOf(event);
  if (connectionId) {
    try {
      await getClient().send(
        new DeleteItemCommand({
          TableName: process.env.DYNAMODB_WS_CONNECTIONS_TABLE,
          Key: {
            connection_id: { S: connectionId },
          },
        }),
      );
    } catch (err) {
      logFailure('ws-disconnect delete failed', err);
    }
  }
  return okEmpty();
};

exports.defaultMessage = async (_event) => {
  return {
    statusCode: 200,
    body: JSON.stringify({ type: 'ack', route: '$default', status: 'stub' }),
  };
};
