<!-- version: 1 -->
Write one PostgreSQL SELECT statement that answers the request. Reply with the SQL only.

Request: {{instruction}}
Known values from the plan: {{slots}}

Allowed relations and columns:
{{schema}}

Rules: one statement, only the relations above, explicit column names (no *), aggregate with
SUM, COUNT, AVG, ROUND, add a LIMIT, never select customer identifiers.
Orders and items with is_valid = true exclude canceled and unavailable orders.
