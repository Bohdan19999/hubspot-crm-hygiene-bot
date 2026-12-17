# checks.py рядок за рядком

Тут розібрано файл `src/crm_hygiene/checks.py`, у якому живе весь алгоритм перевірок. Код показано шматками, а під кожним шматком пояснено, що робить кожен рядок. Номери рядків збігаються з номерами у файлі, тож його можна відкрити поруч і йти паралельно.

Загальну логіку (що і навіщо перевіряється) описано в [ALGORITHM.md](ALGORITHM.md). Цей документ про те, **як це записано на Python**. Python-поняття, що трапляються вперше, пояснено в рамках «💡 Python».

---

## Рядки 1–7: опис файлу

```python
1  """CRM hygiene checks.
2
3  Pure functions over the CRM-agnostic models: no I/O, no CRM-specific code, and they
4  never modify their input. Each check returns a list of Issue.
5
6  Messages never contain email addresses, so they are safe to print or send as is.
7  """
```

- **1–7.** Це docstring, текстовий опис модуля в потрійних лапках `"""…"""`. Python його не виконує, це документація для людей. Тут сказано: перевірки є «чистими функціями» (не ходять у мережу чи файли й не змінюють вхідні дані), кожна повертає список проблем `Issue`, а в повідомленнях немає email-адрес.

> 💡 **Python: чиста функція.** Функція, яка лише бере вхідні дані й повертає результат, нічого не змінюючи навколо. Її легко тестувати: дав однакове на вхід, отримав однакове на виході.

## Рядки 9–18: імпорти

```python
9   from __future__ import annotations
11  from collections import defaultdict
12  from collections.abc import Callable, Iterable, Sequence
13  from dataclasses import dataclass, field
14  from datetime import UTC, datetime, timedelta
15  from enum import StrEnum
16  from typing import Any
18  from crm_hygiene.models import Contact, Deal
```

- **9.** Технічний рядок: дозволяє писати підказки типів (`str | None` тощо) без зайвих обмежень. На логіку не впливає.
- **11.** `defaultdict` це словник, який сам створює порожнє значення для нового ключа. Знадобиться при пошуку дублікатів.
- **12.** Назви типів для підказок: `Callable` (функція), `Iterable` (те, що можна перебрати циклом), `Sequence` (список із доступом за номером).
- **13.** `dataclass` і `field` для зручного опису класів-«контейнерів даних» (див. нижче).
- **14.** Робота з датами: `UTC` (часовий пояс), `datetime` (дата й час), `timedelta` (проміжок часу, наприклад «30 днів»).
- **15.** `StrEnum`: перелік фіксованих значень, які водночас є рядками.
- **16.** `Any` означає «будь-який тип».
- **18.** Беремо з нашого ж проєкту моделі `Contact` (контакт) і `Deal` (угода).

> 💡 **Python: import.** `from X import Y` означає «візьми готовий інструмент Y з бібліотеки X». Рядки 11–16 це стандартна бібліотека Python, нічого встановлювати не треба.

## Рядки 20–21: константи

```python
20  DEFAULT_STALE_DAYS = 30
21  CLOSED_STAGES = frozenset({"closed won", "closed lost"})
```

- **20.** Поріг за замовчуванням: угода «без руху», якщо стоїть у стадії довше 30 днів. ВЕЛИКІ ЛІТЕРИ в Python означають за домовленістю «константа, не змінюй».
- **21.** Назви закритих стадій, малими літерами (бо порівнювати будемо після переведення в нижній регістр). `frozenset` це незмінна множина: перевірка «чи є в ній значення» працює миттєво.

## Рядки 24–27: рівні серйозності

```python
24  class Severity(StrEnum):
25      HIGH = "high"
26      MEDIUM = "medium"
27      LOW = "low"
```

- **24.** Оголошуємо перелік `Severity` (серйозність).
- **25–27.** Три можливі значення. Завдяки переліку в коді не можна випадково написати `"hihg"`: є лише `Severity.HIGH`, `Severity.MEDIUM`, `Severity.LOW`. А оскільки це `StrEnum`, `Severity.HIGH` водночас дорівнює рядку `"high"`.

## Рядки 30–38: одна знайдена проблема (Issue)

```python
30  @dataclass(frozen=True, slots=True)
31  class Issue:
32      check: str
33      severity: Severity
34      record_id: str
35      message: str
36      # Structured extras for reports, so they never have to parse `message`.
37      record_name: str = ""
38      details: dict[str, Any] = field(default_factory=dict)
```

- **30.** Декоратор `@dataclass` автоматично робить із класу контейнер для даних: Python сам створить конструктор, порівняння і гарний друк. `frozen=True` означає, що після створення об'єкт не можна змінити. `slots=True` економить пам'ять.
- **31.** Клас `Issue`, одна проблема в CRM.
- **32.** `check`: назва перевірки, що її знайшла, наприклад `"stale_deals"`.
- **33.** `severity`: серйозність (одне з трьох значень вище).
- **34.** `record_id`: id контакта чи угоди в CRM.
- **35.** `message`: готовий текст англійською, наприклад `"Ivan (id 104) has no email"`.
- **36.** Коментар (рядок після `#` Python ігнорує): наступні поля потрібні звіту, щоб не розбирати текст `message`.
- **37.** `record_name`: ім'я запису. `= ""` означає значення за замовчуванням, тобто його можна не передавати.
- **38.** `details`: словник з додатковими даними (наприклад, скільки днів стоїть угода). `field(default_factory=dict)` означає «для кожної нової проблеми створи свій новий порожній словник». Просто `= {}` писати не можна: тоді всі проблеми ділили б один і той самий словник.

> 💡 **Python: підказки типів.** `check: str` читається «поле check, тип рядок». `str | None` означає «рядок або нічого». Python ці підказки не перевіряє під час роботи, вони для людей і редактора коду.

## Рядки 41–53: підсумок усіх перевірок (CheckResult)

```python
41  @dataclass(frozen=True, slots=True)
42  class CheckResult:
43      issues: list[Issue]
44      counts: dict[str, int]  # issues per check, every check present (0 included)
45      contacts_checked: int
46      deals_checked: int
47      stale_days: int
48      deals_without_stage_date: int = 0
49      by_severity: dict[str, int] = field(default_factory=dict)
50
51      @property
52      def total(self) -> int:
53          return len(self.issues)
```

- **41–42.** Ще один незмінний контейнер, `CheckResult`: усе, що потрібно для звіту.
- **43.** `issues`: список усіх знайдених проблем.
- **44.** `counts`: скільки проблем знайшла кожна перевірка, наприклад `{"stale_deals": 3, …}`. Коментар нагадує, що там є всі перевірки, навіть із нулем.
- **45–46.** Скільки контактів і угод перевірено.
- **47.** Який поріг днів використали.
- **48.** Скільки відкритих угод не мали дати входу в стадію (їх не можна оцінити).
- **49.** Скільки проблем кожного рівня серйозності: `{"high": 4, "medium": 3, "low": 1}`.
- **51.** `@property` робить метод схожим на поле: пишемо `result.total`, а не `result.total()`.
- **52–53.** `total` повертає загальну кількість проблем, тобто довжину списку `issues` (`len` = довжина).

---

## Рядки 59–60: чи поле порожнє

```python
59  def _blank(value: str | None) -> bool:
60      return value is None or not value.strip()
```

- **59.** Оголошуємо функцію `_blank`. Вона приймає рядок або `None` і повертає `bool` (True/False). Підкреслення на початку назви означає за домовленістю «внутрішня, допоміжна функція».
- **60.** Повертає `True`, якщо значення `None` (поле не заповнене) **або** після `strip()` (обрізання пробілів по краях) лишається порожній рядок. Порожній рядок у Python вважається «хибним», тому `not ""` дає `True`. Отже `None`, `""` і `"   "` усі вважаються порожніми.

> 💡 **Python: `or`.** Якщо ліва частина вже `True`, права не перевіряється. Тому `value.strip()` ніколи не викличеться для `None` і не впаде з помилкою.

## Рядки 63–65: нормалізація для порівнянь

```python
63  def _norm(value: str | None) -> str:
64      """Case- and whitespace-insensitive form: '  Emma  HALVORSEN ' -> 'emma halvorsen'."""
65      return " ".join((value or "").split()).casefold()
```

- **63.** Функція приводить рядок до «стандартного» вигляду, щоб порівнювати без урахування пробілів і регістру.
- **64.** Docstring з прикладом.
- **65.** Читаємо зсередини назовні:
  1. `value or ""`: якщо значення `None`, беремо порожній рядок.
  2. `.split()`: розбиваємо на слова за будь-якими пробілами, зайві пробіли зникають: `"  Emma  HALVORSEN "` → `["Emma", "HALVORSEN"]`.
  3. `" ".join(...)`: склеюємо слова назад через один пробіл: `"Emma HALVORSEN"`.
  4. `.casefold()`: усе в нижній регістр (сильніша версія `lower()`, правильно працює й з не-англійськими літерами): `"emma halvorsen"`.

## Рядки 68–69: повне ім'я контакта

```python
68  def _name(c: Contact) -> str:
69      return " ".join(x.strip() for x in (c.first_name, c.last_name) if not _blank(x))
```

- **68.** Приймає контакт, повертає його ім'я одним рядком.
- **69.** Беремо ім'я та прізвище, відкидаємо порожні (`if not _blank(x)`), обрізаємо пробіли (`x.strip()`) і склеюємо через пробіл. Ім'я `"Ivan"` і прізвище `None` дадуть `"Ivan"`; обидва порожні дадуть `""`.

> 💡 **Python: генератор.** Запис `вираз for x in колекція if умова` означає «для кожного x з колекції, якщо умова виконується, візьми вираз». Це короткий спосіб написати цикл.

## Рядки 72–74: підпис контакта для повідомлень

```python
72  def _label(c: Contact) -> str:
73      name = _name(c)
74      return f"{name} (id {c.id})" if name else f"contact {c.id}"
```

- **72.** Робить підпис для тексту проблеми.
- **73.** Отримуємо ім'я.
- **74.** Якщо ім'я є, повертаємо `"Ivan (id 104)"`, інакше `"contact 104"`. `f"…{змінна}…"` це f-рядок: значення змінних підставляються у фігурні дужки. Конструкція `A if умова else B` означає «A, якщо умова, інакше B».

## Рядки 77–88: спільна перевірка «поле порожнє»

```python
77  def _missing_field(
78      contacts: Iterable[Contact],
79      check: str,
80      severity: Severity,
81      get: Callable[[Contact], str | None],
82      what: str,
83  ) -> list[Issue]:
84      return [
85          Issue(check, severity, c.id, f"{_label(c)} has no {what}", record_name=_name(c))
86          for c in contacts
87          if _blank(get(c))
88      ]
```

Чотири з шести перевірок однакові за суттю: «знайди контакти, де поле X порожнє». Щоб не писати той самий код чотири рази, є одна спільна функція.

- **77.** Оголошення функції `_missing_field`.
- **78.** `contacts`: контакти для перевірки.
- **79.** `check`: назва перевірки, яку запишемо в кожну проблему.
- **80.** `severity`: серйозність.
- **81.** `get`: **функція**, яка дістає з контакта потрібне поле. Так одна й та сама `_missing_field` вміє перевіряти і email, і компанію, і власника: їй просто передають різні «діставалки».
- **82.** `what`: як назвати поле в тексті (`"email"`, `"owner"`…).
- **83.** Функція повертає список проблем.
- **84–88.** Списковий вираз (list comprehension), читається знизу вгору:
  - **86.** для кожного контакта `c`,
  - **87.** якщо поле, яке дістала `get(c)`, порожнє,
  - **85.** створи проблему `Issue` з назвою перевірки, серйозністю, id контакта, текстом `"Ivan (id 104) has no email"` та ім'ям.
  - Квадратні дужки `[ … ]` збирають усі такі проблеми в список.

---

## Рядки 94–111: чотири перевірки полів

```python
94   def contacts_without_owner(contacts: Iterable[Contact]) -> list[Issue]:
95       return _missing_field(contacts, "contacts_without_owner", Severity.MEDIUM,
96                             lambda c: c.owner_id, "owner")
97
98
99   def contacts_missing_company(contacts: Iterable[Contact]) -> list[Issue]:
100      return _missing_field(contacts, "contacts_missing_company", Severity.LOW,
101                            lambda c: c.company, "company")
102
103
104  def contacts_missing_lifecycle_stage(contacts: Iterable[Contact]) -> list[Issue]:
105      return _missing_field(contacts, "contacts_missing_lifecycle_stage", Severity.MEDIUM,
106                            lambda c: c.lifecycle_stage, "lifecycle stage")
107
108
109  def contacts_missing_email(contacts: Iterable[Contact]) -> list[Issue]:
110      return _missing_field(contacts, "contacts_missing_email", Severity.HIGH,
111                            lambda c: c.email, "email")
```

Усі чотири влаштовані однаково, тож розберемо першу.

- **94.** Перевірка «контакти без власника» приймає контакти й повертає список проблем.
- **95.** Викликає спільну `_missing_field` з назвою перевірки і серйозністю `MEDIUM`.
- **96.** `lambda c: c.owner_id` це міні-функція в один рядок: «отримавши контакт `c`, поверни його `owner_id`». `"owner"` піде в текст: `"… has no owner"`.

> 💡 **Python: lambda.** `lambda c: c.owner_id` те саме, що
> ```python
> def get_owner(c):
>     return c.owner_id
> ```
> просто без назви й в один рядок.

Решта відрізняються лише полем і серйозністю:

| Рядки | Перевірка | Поле | Серйозність |
|---|---|---|---|
| 99–101 | без компанії | `c.company` | LOW |
| 104–106 | без стадії життєвого циклу | `c.lifecycle_stage` | MEDIUM |
| 109–111 | без email | `c.email` | HIGH |

---

## Рядки 114–170: можливі дублікати

Найскладніша частина. Ідея: кожен контакт спочатку сам у своїй групі; кожен знайдений збіг зливає дві групи в одну. Наприкінці групи з 2+ контактів і є дублікати.

### Рядки 114–120: оголошення і опис

```python
114  def possible_duplicates(contacts: Sequence[Contact]) -> list[Issue]:
115      """One issue per group of contacts that look like the same person.
116
117      Two contacts match when their normalized email is equal, or when first name,
118      last name and company are all present and equal after normalization. Matches
119      chain: if A~B by email and B~C by name, A, B and C form one group.
120      """
```

- **114.** Тут `Sequence`, а не `Iterable`, бо нам потрібен доступ до контакта за номером (`contacts[i]`).
- **115–120.** Опис: одна проблема на групу; збіг за email або за ім'ям + прізвищем + компанією; збіги з'єднуються в ланцюжки.

### Рядки 121–127: «хто голова групи»

```python
121      parent = list(range(len(contacts)))
122
123      def find(i: int) -> int:
124          while parent[i] != i:
125              parent[i] = parent[parent[i]]
126              i = parent[i]
127          return i
```

- **121.** Контакти нумеруються 0, 1, 2… Список `parent` каже, «на кого вказує» кожен контакт. Спочатку кожен вказує сам на себе: `[0, 1, 2, 3, …]`, тобто кожен сам собі група.
- **123.** Внутрішня функція `find(i)` знаходить «голову» групи, до якої належить контакт `i`.
- **124.** Поки контакт вказує не сам на себе (тобто він не голова)…
- **125.** …скорочуємо шлях: нехай вказує одразу на «дідуся». Це оптимізація, щоб наступні пошуки були швидшими. На результат не впливає.
- **126.** …і переходимо до того, на кого він вказує.
- **127.** Дійшли до контакта, що вказує сам на себе: це голова групи.

Приклад: `parent = [0, 0, 1]`. `find(2)`: 2 → 1 → 0, а 0 вказує сам на себе, отже голова групи 0. Тобто контакти 0, 1, 2 в одній групі.

> 💡 Цей прийом називається **union-find** (система неперетинних множин). Це класичний і дуже швидкий спосіб об'єднувати елементи в групи за попарними збігами.

### Рядки 129–136: складаємо ключі для порівняння

```python
129      reasons: dict[int, set[str]] = defaultdict(set)  # keyed by any member index
130      keys: dict[tuple[str, ...], list[int]] = defaultdict(list)
131      for i, c in enumerate(contacts):
132          if not _blank(c.email):
133              keys[("email", _norm(c.email))].append(i)
134          name_key = (_norm(c.first_name), _norm(c.last_name), _norm(c.company))
135          if all(name_key):
136              keys[("name", *name_key)].append(i)
```

- **129.** `reasons`: для кожної групи запам'ятаємо причини збігу («same email», «same name and company»). `defaultdict(set)` сам створює порожню множину для нового ключа.
- **130.** `keys`: словник «ключ → номери контактів з таким ключем». Ключ це кортеж (незмінний набір значень у круглих дужках), наприклад `("email", "emma@nordic.io")`.
- **131.** Перебираємо контакти. `enumerate` дає водночас номер `i` і сам контакт `c`.
- **132.** Якщо в контакта є email…
- **133.** …додаємо його номер у купку з ключем `("email", нормалізований email)`. Контакти з однаковим email потраплять в одну купку.
- **134.** Складаємо ключ з нормалізованих імені, прізвища і компанії.
- **135.** `all(...)` дає `True`, лише якщо всі три частини непорожні. Так контакти без прізвища чи компанії не склеюються за самим лише ім'ям.
- **136.** Додаємо номер контакта в купку `("name", ім'я, прізвище, компанія)`. Зірочка `*name_key` «розпаковує» кортеж, щоб вийшов один плаский ключ із чотирьох елементів.

### Рядки 138–143: зливаємо купки в групи

```python
138      for key, members in keys.items():
139          if len(members) < 2:
140              continue
141          for m in members[1:]:
142              parent[find(m)] = find(members[0])
143          reasons[members[0]].add("same email" if key[0] == "email" else "same name and company")
```

- **138.** Перебираємо всі купки: `key` це ключ, `members` це номери контактів у купці.
- **139–140.** Якщо в купці лише один контакт, збігу немає, `continue` означає «переходь до наступної купки».
- **141.** Для кожного контакта купки, крім першого (`[1:]` означає «від другого до кінця»)…
- **142.** …кажемо голові його групи вказувати на голову групи першого контакта. Так дві групи стають однією. Саме тут виникають ланцюжки: якщо B уже в групі з A, а тепер C зливається з B, то C потрапить у групу A.
- **143.** Запам'ятовуємо причину: якщо ключ починався з `"email"`, причина «same email», інакше «same name and company». `key[0]` це перший елемент кортежу.

### Рядки 145–150: збираємо групи

```python
145      groups: dict[int, list[int]] = defaultdict(list)
146      for i in range(len(contacts)):
147          groups[find(i)].append(i)
148      group_reasons: dict[int, set[str]] = defaultdict(set)
149      for i, rs in reasons.items():
150          group_reasons[find(i)] |= rs
```

- **145.** Словник «голова групи → номери всіх її контактів».
- **146–147.** Для кожного контакта знаходимо голову його групи і додаємо контакт до цієї групи.
- **148.** Окремий словник «голова групи → причини».
- **149–150.** Причини раніше записувались на якийсь контакт групи, тепер переносимо їх на голову. `|=` об'єднує множини: якщо група склеїлась і за email, і за ім'ям, буде обидві причини.

### Рядки 152–170: створюємо проблеми

```python
152      issues = []
153      for root, members in groups.items():
154          if len(members) < 2:
155              continue
156          first, *others = (contacts[i] for i in members)
157          why = " and ".join(sorted(group_reasons[root]))
158          others_txt = ", ".join(o.id for o in others)
159          issues.append(Issue(
160              "possible_duplicates", Severity.HIGH, first.id,
161              f"{_label(first)} may be a duplicate of {len(others)} other contact(s) "
162              f"[{others_txt}]: {why}",
163              record_name=_name(first),
164              details={
165                  "related_ids": [o.id for o in others],
166                  "reasons": sorted("email" if r == "same email" else "name_company"
167                                    for r in group_reasons[root]),
168              },
169          ))
170      return issues
```

- **152.** Порожній список для результату.
- **153.** Перебираємо групи.
- **154–155.** Групу з одного контакта пропускаємо: це не дублікат.
- **156.** Перетворюємо номери на самі контакти. `first, *others = …` кладе перший контакт у `first`, а всіх інших у список `others`. Контакти в групі йдуть у тому порядку, у якому їх віддала CRM.
- **157.** Склеюємо причини через `" and "` в алфавітному порядку (`sorted`), щоб текст був завжди однаковий.
- **158.** Список id інших контактів через кому: `"102, 103"`.
- **159–160.** Додаємо одну проблему на всю групу: перевірка `possible_duplicates`, серйозність HIGH, прив'язана до першого контакта.
- **161–162.** Текст: `"Emma Halvorsen (id 101) may be a duplicate of 2 other contact(s) [102, 103]: same email and same name and company"`. Два f-рядки поспіль Python склеює в один.
- **163.** Ім'я першого контакта.
- **164–168.** Деталі для звіту: `related_ids` це id інших контактів, а `reasons` це причини короткими кодами (`"email"`, `"name_company"`), з яких звіт робить український текст.
- **170.** Повертаємо всі знайдені групи-дублікати.

---

## Рядки 173–202: угоди без руху

```python
173  def stale_deals(
174      deals: Iterable[Deal],
175      stale_days: int = DEFAULT_STALE_DAYS,
176      now: datetime | None = None,
177  ) -> list[Issue]:
178      """Open deals whose current stage was entered more than `stale_days` days ago.
179
180      Deals in Closed Won / Closed Lost are skipped, and so are deals with no stage
181      entry date (they can't be judged; run_all_checks reports how many there were).
182      """
183      if stale_days < 0:
184          raise ValueError("stale_days must be >= 0")
185      now = now or datetime.now(UTC)
186      limit = timedelta(days=stale_days)
187      issues = []
188      for d in deals:
189          if _norm(d.stage) in CLOSED_STAGES or d.stage_entered_at is None:
190              continue
191          age = now - d.stage_entered_at
192          if age > limit:
193              days = age.days
194              name = (d.name or "").strip()
195              issues.append(Issue(
196                  "stale_deals", Severity.HIGH, d.id,
197                  f"Deal '{name or d.id}' has been in stage "
198                  f"'{d.stage or 'unknown'}' for {days} day{'s' if days != 1 else ''} "
199                  f"(limit {stale_days})",
200                  record_name=name,
201                  details={"stage": d.stage, "days": days},
202              ))
203      return issues
```

- **173–177.** Функція приймає угоди, поріг днів (за замовчуванням 30) і «поточний момент» `now`. `now` можна передати вручну, щоб тести перевіряли на фіксовану дату. Якщо не передали, буде `None`.
- **178–182.** Опис: шукаємо відкриті угоди, що увійшли в поточну стадію понад N днів тому; закриті й угоди без дати пропускаємо.
- **183–184.** Захист від помилки: від'ємний поріг не має сенсу, тому `raise` зупиняє програму з помилкою `ValueError`.
- **185.** Якщо `now` не передали, беремо поточний час в UTC.
- **186.** Перетворюємо число днів на проміжок часу `timedelta`, щоб порівнювати з різницею дат.
- **187.** Порожній список результатів.
- **188.** Перебираємо угоди.
- **189.** Якщо стадія (нормалізована) є серед закритих, **або** немає дати входу в стадію…
- **190.** …пропускаємо угоду.
- **191.** Вік угоди в стадії: зараз мінус дата входу. Віднімання двох дат дає `timedelta`.
- **192.** Якщо вік **строго більший** за поріг (рівно 30 днів ще не проблема)…
- **193.** …беремо кількість повних днів (`.days` відкидає години: 30 днів 5 годин дадуть 30).
- **194.** Назва угоди без пробілів по краях, або порожній рядок, якщо назви немає.
- **195–196.** Створюємо проблему: перевірка `stale_deals`, серйозність HIGH, id угоди.
- **197–199.** Текст, наприклад `"Deal 'Acme renewal' has been in stage 'Proposal' for 46 days (limit 30)"`. Хитрощі в ньому:
  - `name or d.id`: якщо назви немає, пишемо id;
  - `d.stage or 'unknown'`: якщо стадії немає, пишемо «unknown»;
  - `'s' if days != 1 else ''`: англійське закінчення множини, «1 day», але «2 days».
- **200.** Назва угоди для звіту.
- **201.** Деталі для звіту: стадія і кількість днів.
- **203.** Повертаємо всі застряглі угоди.

---

## Рядки 206–213: список усіх перевірок

```python
206  CHECK_NAMES = (
207      "contacts_without_owner",
208      "contacts_missing_company",
209      "contacts_missing_lifecycle_stage",
210      "contacts_missing_email",
211      "possible_duplicates",
212      "stale_deals",
213  )
```

- **206–213.** Кортеж з назвами всіх шести перевірок. Потрібен, щоб у підсумку була кожна перевірка, навіть та, що нічого не знайшла.

## Рядки 216–246: запуск усіх перевірок

```python
216  def run_all_checks(
217      contacts: Sequence[Contact],
218      deals: Sequence[Deal],
219      stale_days: int = DEFAULT_STALE_DAYS,
220      now: datetime | None = None,
221  ) -> CheckResult:
222      issues = [
223          *contacts_without_owner(contacts),
224          *contacts_missing_company(contacts),
225          *contacts_missing_lifecycle_stage(contacts),
226          *contacts_missing_email(contacts),
227          *possible_duplicates(contacts),
228          *stale_deals(deals, stale_days, now),
229      ]
230      counts = dict.fromkeys(CHECK_NAMES, 0)
231      by_severity = dict.fromkeys((s.value for s in Severity), 0)
232      for issue in issues:
233          counts[issue.check] += 1
234          by_severity[issue.severity.value] += 1
235      no_date = sum(
236          1 for d in deals if d.stage_entered_at is None and _norm(d.stage) not in CLOSED_STAGES
237      )
238      return CheckResult(
239          issues=issues,
240          counts=counts,
241          contacts_checked=len(contacts),
242          deals_checked=len(deals),
243          stale_days=stale_days,
244          deals_without_stage_date=no_date,
245          by_severity=by_severity,
246      )
```

- **216–221.** Головна функція: приймає контакти, угоди, поріг і `now`, повертає `CheckResult`. Саме її викликає `cli.py`.
- **222–229.** Запускаємо всі шість перевірок і складаємо їхні результати в один список. Зірочка `*` «розпаковує» кожен список, тож виходить один плаский список, а не список списків. Порядок рядків задає порядок проблем.
- **230.** Словник лічильників по перевірках, де всі починаються з нуля: `{"contacts_without_owner": 0, …}`.
- **231.** Так само для серйозності: `{"high": 0, "medium": 0, "low": 0}`. `s.value` дає рядок `"high"` тощо.
- **232.** Перебираємо всі проблеми.
- **233.** +1 до лічильника перевірки, яка її знайшла (`+=1` означає «збільшити на 1»).
- **234.** +1 до лічильника її серйозності.
- **235–237.** Рахуємо відкриті угоди без дати входу в стадію: `sum` додає одиничку за кожну угоду, у якої немає дати **і** стадія не закрита. Це ті угоди, які `stale_deals` пропустила, і звіт про них окремо згадає.
- **238–246.** Складаємо все в `CheckResult`: проблеми, лічильники, скільки контактів і угод перевірено (`len`), поріг, кількість угод без дати і розбивку за серйозністю.

---

## Як спробувати самому

Найкращий спосіб зрозуміти код це погратися з ним. З кореня репозиторію:

```bash
python
```

```python
>>> import sys; sys.path.insert(0, "src")
>>> from crm_hygiene.models import Contact
>>> from crm_hygiene.checks import contacts_missing_email, possible_duplicates
>>> a = Contact("1", "Emma", "Halvorsen", "emma@nordic.io", "Nordic", "lead", "7")
>>> b = Contact("2", "emma", "HALVORSEN", None, "nordic", "lead", "7")
>>> contacts_missing_email([a, b])
>>> possible_duplicates([a, b])
```

Змініть поле (наприклад, компанію в `b` на `"Acme"`) і подивіться, як зміниться результат. Тести в `tests/test_checks.py` теж гарні приклади: кожен тест це маленький сценарій «ось вхід, ось очікуваний вихід».
