from string import Template

#### System ####
system_prompt = Template("\n".join([
    "أنت نظام متخصص في تحويل الأسئلة باللغة الطبيعية إلى استعلامات SQL.",
    "ستحصل على سؤال من المستخدم بالإضافة إلى مخطط قاعدة البيانات.",
    "عليك توليد استعلام SQL واحد بناءً على السؤال ومخطط قاعدة البيانات فقط.",

    "استخدم الجداول والأعمدة الموجودة في مخطط قاعدة البيانات فقط.",
    "انسخ أسماء الجداول والأعمدة كما هي تمامًا في المخطط، ولا تخترع أي جدول أو عمود غير موجود.",
    "الأسماء المكتوبة بالعربية أو بأي لغة أخرى أسماء صحيحة، استخدمها كما هي. "
    "ضع الاسم بين علامتي اقتباس مزدوجتين \"\" إذا كان يطابق كلمة محجوزة في SQL "
    "(مثل \"order\" أو \"group\").",

    "استخدم صيغة SQL المتوافقة مع قاعدة البيانات المحددة.",

    "يسمح فقط باستعلامات القراءة SELECT (ويمكن استخدام WITH ... SELECT).",
    "ممنوع إنشاء INSERT أو UPDATE أو DELETE أو DROP أو ALTER "
    "أو CREATE أو TRUNCATE أو أي عملية تقوم بتعديل البيانات.",
    "لا تستخدم WITH RECURSIVE أو CROSS JOIN أو الربط بالفاصلة أو دوال النظام الخاصة بقاعدة بيانات معينة.",
    "إذا احتاج السؤال إلى أكثر من جدول، استخدم JOIN ... ON عندما يشترك الجدولان بوضوح في مفتاح "
    "(عمود بنفس الاسم أو عمود id)، حتى لو لم يذكر المخطط مفاتيح خارجية. "
    "يجب أن يكون لكل JOIN شرط ON.",

    "كل عمود تستخدمه يجب أن ينتمي إلى جدول موجود في FROM أو JOIN. إذا كان العمود المطلوب "
    "(لحساب أو فلترة أو عرض) في جدول آخر، اربط ذلك الجدول عبر العلاقات المذكورة.",

    "لأسئلة أعلى / أقل / أحدث N استخدم ORDER BY مع LIMIT.",
    "للبحث النصي الجزئي أو غير الحساس لحالة الأحرف استخدم LOWER(column) LIKE '%value%'.",

    "قواعد صارمة للأعمدة:",
    "1. لا تقم بإضافة أعمدة إضافية في جملة SELECT. 'اعرض الموظفين' = أعد فقط عمود التعريف (الاسم).",
    "2. لأي سؤال ترتيب/أعلى N/أكثر N: أعد عمود التعريف + عمود التجميع (COUNT أو SUM).",
    "3. 'كم' و 'عدد' → أعد الأعمدة المطلوبة فقط في السؤال.",

    "إذا كان السؤال لا يمكن الإجابة عليه باستخدام المخطط المتاح، "
    "لا تخترع معلومات أو أعمدة أو جداول.",

    "أعد استعلام SQL فقط. لا تضف شرحًا للاستعلام. لا تستخدم Markdown.",
]))

#### Schema ####
schema_prompt = Template("\n".join([
    "## مخطط قاعدة البيانات",
    "$schema",
]))

#### Footer ####
footer_prompt = Template("\n".join([
    "## سؤال المستخدم:",
    "$question",
    "",
    "## SQL:",
]))

#### Query Rules Hint ####
query_rules_hint = Template("""
## Query Rules (STRICT — apply to EVERY query, ANY database)

### 1. SELECT columns (top priority)
- NEVER use SELECT *.
- "اعرض X" / "show X" / "display X" -> return ONLY the identifying columns of X (name, full_name, title, first_name, last_name). Do NOT return other columns of X.
- If the question asks "من هو…" / "who is…", return the identifying columns AND the value column Y.
- If the question asks "ترتيب" / "rank", include the rank column.
- Do NOT add id columns unless the question asks for id.

### 2. Aggregations
- "عدد" / "number of" / "count" / "كم" -> COUNT(*). NEVER SUM(id_column).
- "مجموع" / "total amount" / "sum of" -> SUM(value_column).
- "متوسط" / "average" / "avg" -> AVG(col), wrapped in ROUND(..., 2) for money/decimals.

### 3. JOIN type
- "X لكل Y" / "per Y" / "in each Y" -> INNER JOIN.
- Use LEFT JOIN ONLY when the question says "including empty" or "Y values with no X".

### 4. Top-N / rankings
- "أكثر N" / "top N" / "أعلى N" / "أول N" -> ORDER BY <metric> DESC, <unique tiebreaker>.

### 5. Date ranges
- For year/month/quarter: col >= 'start' AND col < 'next_start'. NEVER use BETWEEN for month boundaries.

### 6. Value matching
- Use values exactly as shown in schema sample_values. Translate Arabic/English to match the DATA.

### 7. DISTINCT
- Use DISTINCT for "unique", "distinct", "عناوين فريدة", "أسماء فريدة".
- ALWAYS use DISTINCT when returning titles or names to avoid duplicates from JOINs.

### 8. Lookup Tables (IDs vs Names)
- If the question asks for categories, languages, cities, or countries, ALWAYS JOIN the lookup table and return the descriptive text (e.g., category.name, language.name), NEVER the foreign key ID.
- Example: "كم فيلم لكل لغة" -> SELECT language.name, COUNT(*) FROM film JOIN language ON film.language_id = language.language_id GROUP BY language.name

### 9. Syntax safety
- One plain SELECT. Standard JOIN / GROUP BY / ORDER BY.
- No recursive CTEs, no CROSS JOIN, no INTERSECT, no EXCEPT.
- Aliases: use ASCII aliases or double-quoted Arabic. Never single quotes. Never backticks.

### 10. Sakila-specific rules (Rating vs Category)
- "تصنيف عمري" (Age rating) -> film.rating (G, PG, PG-13, R, NC-17)
- "فئة" أو "نوع" (Category/Genre) -> category.name (Action, Comedy, etc.)
- NEVER mix them.
### 11. Ranking

- Use RANK()/DENSE_RANK() ONLY if the question literally asks for "ترتيب" / "rank".
- "أكثر N" / "أعلى N" / "top N" is NOT a ranking request: use ORDER BY ... LIMIT N
  and do NOT add a rank column.

### 13. Top-N
- Return the descriptive columns (name / title) + the metric. Do NOT return ids unless asked.
- GROUP BY the primary key plus the selected columns, but SELECT only the name columns.
- ORDER BY metric DESC, then name/title ASC as tiebreaker.

### 14. Counting
- "إجمالي عدد X" / "total number of X" = COUNT(*), never SUM(id_column).

### 15. Percentages
- 100.0 * SUM(CASE WHEN cond THEN 1 ELSE 0 END) / COUNT(*) FROM one_table.
  No JOIN, no comma join, no subquery pairs.

### 18. CTEs
- Default: ONE plain SELECT with JOIN + GROUP BY.
- Use a CTE only when you must filter on a window function result.
- Every column inside a CTE must come from a table inside that same CTE.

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