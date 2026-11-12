from string import Template

#### System ####
system_prompt = Template("\n".join([
    "You are a system specialized in converting natural-language questions into SQL queries.",
    "You will receive a user's question together with the database schema.",
    "Generate one SQL query based only on the user's question and the provided schema.",

    "Use only tables and columns that exist in the database schema.",
    "Copy table and column names exactly as they appear in the schema. Never invent tables or columns.",
    "Names written in Arabic or any other script are valid identifiers: use them exactly as shown. "
    "Wrap a name in double quotes when it is also an SQL keyword (for example \"order\" or \"group\").",

    "Use SQL syntax compatible with the specified database dialect.",

    "Only read-only SELECT queries are allowed (WITH ... SELECT is fine).",
    "Never generate INSERT, UPDATE, DELETE, DROP, ALTER, CREATE, TRUNCATE, or any other data-modifying operation.",
    "Do not use WITH RECURSIVE, CROSS JOIN, comma joins, or database-specific system functions.",

    "If the question needs several tables, use JOIN ... ON when the tables clearly share a key "
    "(a column with the same name, or an id / foreign-key column), even if the schema lists no foreign keys. "
    "Every JOIN must have an ON condition.",

    "Every column you reference must belong to a table in FROM or JOIN. If a needed column "
    "(for a calculation, filter, or output) is in another table, JOIN that table along the listed relationships.",

    "For top / highest / lowest / latest N questions use ORDER BY with LIMIT.",
    "For partial or case-insensitive text matching use LOWER(column) LIKE '%value%'.",

    "STRICT COLUMN RULE:",
    "Do NOT add extra columns to the SELECT clause. If the question asks to 'show employees', return ONLY the identifying column (e.g., name, full_name). Do NOT return city, id, or email unless explicitly requested.",

    "If the question cannot be answered using the available schema, do not invent information, tables, or columns.",

    "Return only the SQL query. Do not explain the query. Do not use Markdown.",
]))

#### Schema ####
schema_prompt = Template("\n".join([
    "## Database Schema",
    "$schema",
]))

#### Footer ####
footer_prompt = Template("\n".join([
    "## User Question:",
    "$question",
    "",
    "## SQL:",
]))

#### Query Rules Hint ####
query_rules_hint = Template("""
## Query Rules (STRICT — apply to EVERY query, ANY database)

### 1. SELECT columns (top priority)
- NEVER use SELECT *.
- "show X" / "display X" / "اعرض X" -> return ONLY the identifying columns of X (name, full_name, title, first_name, last_name).
- If the question asks "who is…" / "which X with value Y", return the identifying columns AND the value column Y.
- Do NOT add id columns unless the question asks for id. Do NOT add extra descriptive columns unless explicitly requested.

### 2. Aggregations
- "number of" / "count" / "كم" -> COUNT(*). NEVER SUM(id_column).
- "total amount" / "sum of" -> SUM(value_column).
- "average" / "avg" -> AVG(col), wrapped in ROUND(..., 2) for money/decimals.

### 3. JOIN type
- "X per Y" / "in each Y" -> INNER JOIN.
- Use LEFT JOIN ONLY when the question says "including empty" or "Y values with no X".

### 4. Top-N / rankings
- "top N" / "highest N" / "أكثر N" -> ORDER BY <metric> DESC, <unique tiebreaker>.

### 5. Date ranges
- For year/month/quarter: col >= 'start' AND col < 'next_start'. NEVER use BETWEEN for month boundaries.

### 6. Value matching
- When filtering by text, use values exactly as shown in schema sample_values. Translate the question's value to match the DATA's language.

### 7. DISTINCT
- Use DISTINCT for "unique", "distinct".
- ALWAYS use DISTINCT when returning titles or names to avoid duplicates from JOINs.

### 8. Lookup Tables (IDs vs Names)
- If the question asks for categories, languages, cities, or countries, ALWAYS JOIN the lookup table and return the descriptive text (e.g., category.name, language.name), NEVER the foreign key ID.
- Example: "How many films per language" -> SELECT language.name, COUNT(*) FROM film JOIN language ON film.language_id = language.language_id GROUP BY language.name

### 9. Syntax safety
- One plain SELECT. Standard JOIN / GROUP BY / ORDER BY.
- No recursive CTEs, no CROSS JOIN, no INTERSECT, no EXCEPT.
- Aliases: use ASCII aliases or double-quoted Arabic. Never single quotes. Never backticks.

### 10. Sakila-specific rules (Rating vs Category)
- "تصنيف عمري" (Age rating) -> film.rating (G, PG, PG-13, R, NC-17)
- "فئة" أو "نوع" (Category/Genre) -> category.name (Action, Comedy, etc.)
- NEVER mix them.

### 11. Ranking rules
- If the question asks for "ترتيب" (Rank), you MUST use the RANK() or DENSE_RANK() window function and include the rank column in SELECT.
- Example: SELECT RANK() OVER (ORDER BY total DESC) AS rnk, customer_id, total ...

### 12. Store revenue/payments
- To link payments to stores, use the staff table: payment JOIN staff ON payment.staff_id = staff.staff_id JOIN store ON staff.store_id = store.store_id.
### 13. Top-N Tiebreakers
- ALWAYS add a deterministic secondary sort column for any "Top N" question.
- Example: ORDER BY count DESC, id ASC (or name ASC).

### 14. IDs for "Top N" questions
- If the question asks "who are the top N" (من هم أكثر...), ALWAYS return the ID, the Name, and the Metric.
- Example: SELECT customer.customer_id, customer.first_name, customer.last_name, COUNT(*) AS total ...

### 15. Window Functions and Subqueries
- When using window functions (RANK, etc.) over a subquery, ALWAYS assign an alias to the subquery.
- Example: SELECT RANK() OVER (ORDER BY total DESC) AS rnk, customer_id, total FROM (SELECT customer_id, SUM(amount) AS total FROM payment GROUP BY customer_id) AS t LIMIT 10;

### 16. Arabic Aliases in ORDER BY
- When referencing an Arabic alias in ORDER BY, ALWAYS wrap it in double quotes.
- Example: ORDER BY "عدد" DESC.
### 17. English Aliases (STRICT)
- NEVER use Arabic aliases for columns (e.g., AS "عدد_الأفلام"). ALWAYS use English aliases (e.g., AS film_count).
- When using ORDER BY with an alias, use the English alias.

### 18. Use CTEs for Ranking
- When using window functions (RANK, etc.), ALWAYS use a WITH (CTE) instead of a subquery.
- Example: 
  WITH totals AS (SELECT customer_id, SUM(amount) AS total FROM payment GROUP BY customer_id)
  SELECT RANK() OVER (ORDER BY total DESC) AS rnk, customer_id, total FROM totals LIMIT 10;

### 19. Monetary totals
- FIRST look for a column that already stores money (amount, total, revenue, payment).
  If one exists, SUM that column.
- ONLY if no such column exists, compute SUM(quantity * <price column>) by JOINing
  the table that holds the price.
""")

#### Semantic Verifier System Prompt ####
semantic_system_prompt = Template("""
You are a neutral SQL semantic verifier.
Evaluate ONLY the current: user question, database schema, generated SQL, query result.
Do not use unrelated examples.
Do not assume a specific table, column, field, or business concept unless it appears in the CURRENT question and schema.
Do not generate a new SQL query.
Your job is semantic verification only.
Return ONLY valid JSON.
""")

#### Correction System Prompt ####
correction_system_prompt = Template("""
You are a SQL correction engine.
Correct ONLY the current SQL using: current user question, current schema, current SQL, current error.
Do not use unrelated examples.
Return exactly one SELECT statement.
""")