# Upstox market feed V3 schema

`MarketDataFeed.proto` was retrieved from the provider's public asset at
https://assets.upstox.com/feed/market-data-feed/v3/MarketDataFeed.proto.
SHA-256: `3e1c939dce2c83a3fef91405c5ca268dfa089aae973319f56685f12a5afcf612`.
It matched the official [SDK example schema](https://github.com/upstox/upstox-python/blob/master/examples/websocket/market_data/v3/MarketDataFeedV3.proto)
after removing comments and whitespace; that repository supplies the adjacent
MIT license notice. `MarketDataFeed_pb2.py` was generated from the asset using
protoc 6.33.5. This is a point-in-time schema snapshot, not proof of current
feed compatibility or a grant of rights to use market data. Verify the current
provider schema and data entitlements before authentic operation.
