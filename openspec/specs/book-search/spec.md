# book-search Specification

## Purpose
Querying the indexed library by free text and presenting the matches, so a reader can find a book by remembering part of its title, author, or series and then locate the file on disk.

## Requirements

### Requirement: Search matches indexed metadata

The `search` command SHALL return books whose title, author names, series, tags, or description match the query, ordered by relevance. The publisher SHALL be matched only by a query that names it, as described under "The publisher matches only when named".

#### Scenario: Title match

- **WHEN** a query matching an indexed book's title is issued
- **THEN** that book is returned

#### Scenario: Author match

- **WHEN** a query matching an indexed book's author name is issued
- **THEN** that author's books are returned

#### Scenario: No matches

- **WHEN** a query matches nothing in the library
- **THEN** the command reports no results and exits successfully

#### Scenario: A co-author matches

- **WHEN** a query matches the second of a book's authors
- **THEN** that book is returned

#### Scenario: Description match

- **WHEN** a query matches words found only in a book's description
- **THEN** that book is returned

### Requirement: Results identify the file on disk

Each search result SHALL carry the book's title, all of its authors, series, series index, and the absolute path of an EPUB that holds it. A book SHALL appear once in the results, and be counted once, however many locations it has. The path shown SHALL be the first of its locations, in path order, that is not marked as missing, or the first of all if every one is. Table output SHALL say how many other locations there are.

A book whose locations are all marked as missing SHALL still be returned, in its usual place, and table output SHALL mark it as missing. If only some are, table output SHALL say how many. Search SHALL rely on the marks left by indexing and SHALL NOT examine the files itself.

#### Scenario: Path accompanies each hit

- **WHEN** a search returns a book
- **THEN** the result includes the absolute path of an EPUB that holds it

#### Scenario: Books lacking series data still render

- **WHEN** a returned book has no series or series index
- **THEN** the result is displayed with those fields blank rather than failing

#### Scenario: All authors are shown

- **WHEN** a returned book has several authors
- **THEN** the result shows their distinct names in order, separated by commas

#### Scenario: A book with several locations

- **WHEN** a search matches a book that is stored at three paths
- **THEN** it is returned and counted once, and the table shows its first path and that there are two more

#### Scenario: Every file of a book is missing

- **WHEN** a search matches a book whose only location is marked as missing
- **THEN** the book is returned and counted, and the table marks it as missing

#### Scenario: One of several files is missing

- **WHEN** a search matches a book whose first location in path order is marked as missing and
  whose second is not
- **THEN** the path shown is the second, the book is not marked as missing, and the table says
  that one of its other locations is

### Requirement: Result count is bounded

Search SHALL accept `--limit/-l`, returning at most the specified positive number of
results and defaulting to 20. Zero SHALL mean unlimited; negative limits SHALL be
rejected. Matching and relevance ordering SHALL be identical in all formats.
Truncated output SHALL report the displayed count and exact total match count, in the
table title for human output and on stderr for structured output.

#### Scenario: Limit is respected

- **WHEN** more books match than the requested positive limit
- **THEN** no more than that many results are returned and the total is reported

#### Scenario: Default limit

- **WHEN** no limit is given
- **THEN** at most 20 results are returned

#### Scenario: Unlimited search

- **WHEN** zero is supplied as the limit
- **THEN** every matching book is returned in relevance order

### Requirement: Malformed queries do not crash

Search SHALL report an error message and exit non-zero when a query given as a full-text
expression cannot be parsed by the engine, rather than presenting a traceback. A query taken
as literal text cannot be malformed and SHALL always be searched for.

#### Scenario: Unparseable query

- **WHEN** a query containing unbalanced full-text syntax is issued as an expression
- **THEN** an error message is shown, no traceback is printed, and the exit status is
  non-zero

#### Scenario: Punctuation in an ordinary query

- **WHEN** a query such as a title containing an apostrophe or hyphen is issued
- **THEN** it is treated as a search for those words and matching books are returned

### Requirement: Searching without a library is explained

Search SHALL tell the user how to build an index when the target database does not exist, and SHALL exit non-zero.

#### Scenario: No database yet

- **WHEN** `search` is run and no database file exists at the resolved path
- **THEN** the message names the missing path, points at the `index` command, and the exit status is non-zero

### Requirement: A query is literal text unless declared otherwise

The `search` command SHALL treat its query argument as literal text by default, matching
books that contain those words. Any text whatsoever SHALL be a usable query: no input in
this mode can be reported as malformed, whatever punctuation or operator-like wording it
carries.

The command SHALL accept an option that instead passes the query to the full-text engine as
an expression, enabling the engine's own syntax for column filters, boolean operators,
prefixes, proximity and phrases.

#### Scenario: A punctuated title is searched for

- **WHEN** a query carrying an apostrophe, hyphen, comma, full stop or other punctuation is
  issued without the expression option
- **THEN** the words are searched for literally, matching books are returned, and no query
  error is reported

#### Scenario: Operator-like text is still literal

- **WHEN** a query that resembles engine syntax -- a bare `AND`, a leading `-`, a
  `name:value` pair, an unbalanced quote -- is issued without the expression option
- **THEN** it is searched for as literal words rather than interpreted or rejected

#### Scenario: Underscores and other bareword punctuation are ordinary

- **WHEN** a query such as `R_AND_D, Inc.` is issued without the expression option
- **THEN** it is searched for literally, with no part of it treated as an operator

#### Scenario: Expression syntax is available on request

- **WHEN** a query using column-filter, boolean, prefix or phrase syntax is issued with the
  expression option
- **THEN** the engine interprets it as an expression and the matching books are returned

#### Scenario: Words are matched together, not as a phrase

- **WHEN** a multi-word query is issued without the expression option
- **THEN** a book containing all of those words matches, whether or not they are adjacent

#### Scenario: A query holding no words matches nothing

- **WHEN** a query that is empty or contains only whitespace is issued without the expression
  option
- **THEN** no books are returned, no error is reported, and the exit status is zero

### Requirement: Search records preserve result fields

Structured search records SHALL include `id`, `title`, `author`, `series`,
`series_index`, the absolute `path`, `description`, `paths`, `missing`, and `missing_paths`. `paths` SHALL list every
location of the book in path order, as an array in JSON formats and as the text of a JSON
array in CSV. `missing_paths` SHALL list those marked as missing in the same way, and `missing`
SHALL be a Boolean that is true only if every location is. Table output SHALL NOT show the
description. Missing series indexes SHALL serialize as JSON
null or an empty CSV cell.

#### Scenario: A result lacks series data

- **WHEN** a matching book has no series index
- **THEN** its structured record preserves that absence without the string `None`

#### Scenario: A result has no description

- **WHEN** a matching book has no description
- **THEN** its structured record holds an empty `description`

#### Scenario: Every location is listed

- **WHEN** a matching book is stored at two paths
- **THEN** its record's `paths` holds both, `path` is the first of them, `missing_paths` is empty,
  and `missing` is false

#### Scenario: Missing files are listed

- **WHEN** a matching book is stored at two paths and the first is marked as missing
- **THEN** its record's `paths` holds both, `path` is the second, `missing_paths` holds the first,
  and `missing` is false

### Requirement: The publisher matches only when named

A query given as a full-text expression SHALL be able to match the publisher by naming its
column, alone or together with other terms. A query given as literal text SHALL NOT match the
publisher, and neither SHALL an expression that does not name it; both SHALL return the books they
would return if the publisher were not indexed. In an expression that does name it, a term without
a column SHALL be matched against every indexed column, the publisher included.

#### Scenario: Search by publisher

- **WHEN** the expression `publisher:reilly` is searched for
- **THEN** every book whose publisher contains that word is returned, however the rest of the name
  is spelled or punctuated

#### Scenario: Publisher together with another term

- **WHEN** the expression `publisher:reilly AND kubernetes` is searched for
- **THEN** only books from that publisher that also match the other term are returned

#### Scenario: Publisher in a list of columns

- **WHEN** an expression names the publisher in a list, as in `{title publisher}:manning`
- **THEN** books with the word in either column are returned

#### Scenario: A plain search does not match the publisher

- **WHEN** a word that occurs only in a book's publisher is searched for as literal text
- **THEN** that book is not returned

#### Scenario: Literal text that looks like a column filter

- **WHEN** `publisher:reilly` is searched for as literal text
- **THEN** it is searched for as words, and does not match the publisher

#### Scenario: An expression that does not name the publisher

- **WHEN** an expression without a mention of the publisher is searched for, using operators,
  phrases, prefixes, or other column filters
- **THEN** no book is returned on account of its publisher

#### Scenario: The word publisher in a phrase

- **WHEN** an expression contains the word `publisher` as a search term and not as a column
- **THEN** it is not taken to name the column

#### Scenario: An invalid expression that names the publisher

- **WHEN** an expression names the publisher but cannot be parsed
- **THEN** it is reported as an invalid query, and the exit status is non-zero

#### Scenario: A dry run before the upgrade

- **WHEN** `search` is run with the dry-run option against a database whose index does not hold
  the publisher
- **THEN** a query that does not name the publisher returns its results, and one that does is
  reported as depending on the pending migration, with exit status 0
