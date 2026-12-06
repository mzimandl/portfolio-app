-- A new kind, 'coin_fee': a fee paid with units of the instrument itself, as crypto
-- networks take their transfer fees. The units leave the oldest lots and what they had cost
-- counts as a fee; nothing is sold, so no profit is realised and the tax report shows no sale.
-- SQLite cannot change a CHECK constraint, so the table is rebuilt.

CREATE TABLE transactions_new (
    id            INTEGER PRIMARY KEY,
    date          TEXT NOT NULL CHECK (date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    instrument_id INTEGER NOT NULL REFERENCES instruments (id),
    kind          TEXT NOT NULL CHECK (kind IN (
                      'buy', 'sell', 'deposit', 'withdrawal', 'dividend', 'staking_reward',
                      'staking_correction', 'coin_fee', 'split', 'fee')),
    quantity      TEXT,                               -- units, positive; direction comes from kind
    price         TEXT,                               -- per unit, in `currency`
    amount        TEXT,                               -- cash in `currency`; net for dividends
    currency      TEXT REFERENCES currencies (code),  -- currency actually paid or received
    fx_rate       TEXT,                               -- base currency per 1 unit of `currency`
    fee           TEXT NOT NULL DEFAULT '0',          -- in base currency
    tax           TEXT,                               -- withholding tax on a dividend, in `currency`
    split_ratio   TEXT,                               -- new units per old unit
    note          TEXT
) STRICT;

INSERT INTO transactions_new
    (id, date, instrument_id, kind, quantity, price, amount, currency, fx_rate, fee, tax,
     split_ratio, note)
SELECT id, date, instrument_id, kind, quantity, price, amount, currency, fx_rate, fee, tax,
       split_ratio, note
FROM transactions;

DROP TABLE transactions;
ALTER TABLE transactions_new RENAME TO transactions;

CREATE INDEX transactions_instrument_date ON transactions (instrument_id, date);
CREATE INDEX transactions_date ON transactions (date);

-- Such fees had been entered as sells with the proceeds as the fee, which realised a profit.
UPDATE transactions
SET kind = 'coin_fee', price = NULL, currency = NULL, fx_rate = NULL, fee = '0', note = NULL
WHERE kind = 'sell'
  AND note = 'Transfer fee paid in coins: sold at the day''s price, same amount as fee';
