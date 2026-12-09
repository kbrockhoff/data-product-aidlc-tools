-- Illustrative only: the merge logic that the customer-merge component
-- references. dpspec does not parse or run transformation code.
select
    m.customer_id,
    m.customer_type,
    m.segment,
    m.account_status,
    m.billing_region,
    m.customer_since,
    m.updated_at
from matched_customers as m
