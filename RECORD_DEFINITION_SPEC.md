# Heket Record Definition Specification

## 1. Purpose

Heket supports user-defined record types for collecting, validating, storing, and presenting structured information.

Record definitions are portable JSON documents that can be created manually or generated using a Large Language Model (LLM). They may represent existing paper forms, scientific observation protocols, equipment records, or other structured data collection requirements.

Creating a new record definition does not require modifications to Heket.

## 2. Document Structure

A Heket record definition must contain three top-level properties:

| Property | Type | Required |
|---|---|---|
| `metadata` | Object | Yes |
| `summary_strings` | Object | Yes |
| `record_definition` | Object | Yes |

The document must be valid JSON.

The filename has no functional significance within Heket but should be meaningful to the user and have a `.json` extension.

## 3. Metadata

The `metadata` object must contain the following properties:

| Property | Type | Required |
|---|---|---|
| `version` | String | Yes |
| `scope` | String | Yes |

### Version

New record definitions must begin with version `"1.00"`.

When modifying an existing record definition, advance its version from the previously known version rather than resetting it to `"1.00"`.

The version represents the version of the individual record definition, not the version of Heket.

### Scope

The scope determines where records of this type are associated within Heket.

Supported values are:

- `"source"` — Records associated with an individual Heket source, such as environmental measurements, field observations, or recorder maintenance.
- `"heket"` — Records associated with the Heket installation as a whole, such as volunteer directories or equipment inventories.

The appropriate scope should be determined from the intended use of the record definition. If the intended scope is unclear, ask the user.

## 4. Summary Strings

The `summary_strings` object contains named JMESPath expressions used to extract or present information from individual records.

JMESPath documentation:

https://jmespath.org/

### Observation

The `observation` property is required and must contain a valid JMESPath expression that returns a human-readable string summarizing an individual record.

Expressions are evaluated against the JSON data of the individual record. Heket's internal record identifiers and metadata are not included in the evaluation context.

The observation summary should identify the most meaningful characteristics of the record without unnecessarily reproducing all its contents.

Expressions should gracefully handle missing or null optional fields.

For example:

```json
"summary_strings": {
    "observation": "not_null(name, '')"
}
```

For summaries containing multiple fields, use appropriate JMESPath functions:

```json
"summary_strings": {
    "observation": "join('', ['pH: ', to_string(not_null(ph, '')), ', temperature ', to_string(not_null(temperature, '')), ' deg ', not_null(temperature_unit, '')])"
}
```

## 5. Record Definition

The `record_definition` object contains the form definition consumed by Jedison.

Heket passes this object directly to Jedison without modification.

Jedison documentation and examples:

https://github.com/germanbisurgi/jedison

Consult the Jedison documentation when selecting supported JSON Schema constructs, field types, validation constraints, and presentation extensions.

Do not assume that every feature of JSON Schema is supported by Jedison.

### Required Properties

The root `title` property is required. It provides the human-readable name of the record type within Heket.

The root `description` property is optional but encouraged when it provides useful context.

### Form Generation Guidelines

When generating a form from an existing document:

- Preserve the original terminology, field ordering, and logical organization wherever possible.
- Select appropriate field types and input controls.
- Preserve documented required fields, permitted values, units, and validation constraints.
- Do not invent scientific requirements or constraints without justification.
- Use only features supported by Jedison.
- Identify any elements of the original document that cannot be faithfully represented.

## 6. Complete Example

The following is an example of a source-scoped water chemistry record definition.

```json
{
    "metadata": {
        "version": "1.00",
        "scope": "source"
    },
    "summary_strings": {
        "observation": "join('', ['pH: ', to_string(not_null(ph, '')), ', temperature ', to_string(not_null(temperature, '')), ' deg ', not_null(temperature_unit, '')])"
    },
    "record_definition": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Water Chemistry",
        "description": "Basic water chemistry measurements.",
        "type": "object",
        "additionalProperties": false,
        "required": [
            "ph",
            "temperature",
            "temperature_unit"
        ],
        "properties": {
            "ph": {
                "title": "pH",
                "type": "number",
                "minimum": 0,
                "maximum": 14
            },
            "temperature": {
                "title": "Water Temperature",
                "type": "number"
            },
            "temperature_unit": {
                "title": "Temperature Unit",
                "type": "string",
                "enum": ["C", "F"],
                "default": "C"
            },
            "notes": {
                "title": "Additional Notes",
                "type": "string",
                "x-format": "textarea"
            }
        }
    }
}
```

## 7. Instructions for LLMs

When generating or modifying a Heket record definition:

1. Follow this specification.
2. Consult the referenced Jedison and JMESPath documentation as necessary.
3. Determine the appropriate record scope.
4. Generate all required properties.
5. Ensure that JMESPath expressions reference fields defined within the form.
6. Check the resulting document for JSON syntax errors and specification compliance.
7. Provide the complete record definition as a downloadable JSON file with a meaningful filename.
8. Separately communicate any assumptions, limitations, or deviations from the user's requirements.

When modifying an existing record definition, preserve unrelated fields and behavior unless the user requests otherwise.

Users should review and test generated record definitions within Heket before using them for operational or scientific data collection.