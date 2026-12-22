-- 021: an order or referral the physician wants now is marked when it is made (order_due in app/main.py) and stays first
-- in its queue until it is closed, also while staff wait for an answer. Existing tasks: not urgent.
ALTER TABLE tasks ADD COLUMN urgent boolean NOT NULL DEFAULT false;
