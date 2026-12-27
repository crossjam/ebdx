## MODIFIED Requirements

### Requirement: Search matches indexed metadata

The `search` command SHALL return books whose title, author names, series, tags, or description match the query, ordered by relevance.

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

Each search result SHALL carry the book's title, all of its authors, series, series index, and the absolute path of the EPUB it came from.

#### Scenario: Path accompanies each hit

- **WHEN** a search returns a book
- **THEN** the result includes the absolute path of the EPUB that produced it

#### Scenario: Books lacking series data still render

- **WHEN** a returned book has no series or series index
- **THEN** the result is displayed with those fields blank rather than failing

#### Scenario: All authors are shown

- **WHEN** a returned book has several authors
- **THEN** the result shows their distinct names in order, separated by commas

### Requirement: Search records preserve result fields

Structured search records SHALL include `id`, `title`, `author`, `series`,
`series_index`, the absolute `path`, and `description`. Table output SHALL NOT show the
description. Missing series indexes SHALL serialize as JSON
null or an empty CSV cell.

#### Scenario: A result lacks series data

- **WHEN** a matching book has no series index
- **THEN** its structured record preserves that absence without the string `None`

#### Scenario: A result has no description

- **WHEN** a matching book has no description
- **THEN** its structured record holds an empty `description`
