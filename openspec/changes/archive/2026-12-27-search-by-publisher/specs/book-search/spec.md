## MODIFIED Requirements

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

## ADDED Requirements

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
