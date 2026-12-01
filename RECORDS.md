# Working with custom records in Heket

Heket can collect additional structured information to complement acoustic monitoring. Instead of prescribing a scientific protocol, it lets you define the information you want to collect. A water chemistry survey, equipment checklist or volunteer directory can all use the same record functionality.

A **record definition** describes a form. A **record** is one completed instance of that form. Definitions are portable JSON files; completed records are persisted in your Heket installation.

## Choose the scope

| Scope | Where the records belong | Examples |
| --- | --- | --- |
| `source` | A particular audio source | Pond pH, field observations, recorder maintenance |
| `heket` | The installation as a whole | Equipment inventory, volunteer contact information |

Choose the scope according to how you want to organize the information. Heket does not require a particular scientific record type to use either scope.

## Create a definition using AI

You do not need to know JSON Schema or JMESPath to create a form. You can use a general-purpose AI assistant that can read the specification and your source material.

1. Gather a blank survey form, preferably a PDF, or write a short description of the information you want to collect.
2. Give your AI assistant the following prompt and attach the source document, if applicable:

   > Read the Heket Record Definition Specification at:
   >
   > https://github.com/lux-k/heket/blob/main/RECORD_DEFINITION_SPEC.md
   >
   > Using the attached document, generate a compatible Heket record definition that reproduces its data collection requirements as closely as possible.
   >
   > Ask me for clarification if necessary, and provide the resulting definition as a downloadable JSON file.

3. Review any assumptions or limitations reported by the assistant. Confirm that the scope and data collection requirements are correct.
4. Save the generated JSON file.

If you do not have an existing form, replace the reference to the attachment with your own requirements. For example, ask for a source-scoped water chemistry form that collects pH, water temperature, units and optional notes. If your AI assistant cannot access GitHub, supply a copy of the specification directly.

Only send the AI assistant blank forms or nonsensitive requirements. There is no need to share completed observations, precise sensitive species locations or real volunteer contact details to generate a definition.

You can also author a definition manually using the [Record Definition Specification](RECORD_DEFINITION_SPEC.md).

## Import a definition

1. Open **Setup → Records**.
2. Under **Upload New Record Definition**, choose the JSON file and select **Upload**.
3. Check **Current Record Definitions**. The definition is listed by its title, version and scope. A green indicator means enabled; red means disabled. Select the indicator to change its state.

An enabled definition is available for creating new records in its scope. Importing a definition does not import completed observations.

## Add and manage records

For a source-scoped definition, open the relevant source information dialog. For an installation-wide definition, open **Setup → Records**.

Select the desired **Record Type** under **Add Record**. Complete the generated form and select **Save**. The record appears under **Current Records** with its definition name, creation time and the observation summary specified by the definition.

Use the available edit and delete controls to maintain saved records. Editing opens the form with its existing data. Deletion removes the saved record, so take care when managing real observations.

## Test before collecting real data

Create a few sample records and compare the generated form against your original protocol. Check required fields, units, ranges, choice lists, dates, optional fields and the observation summary. Check that measurement choices are not silently preselected when an explicit observation is needed.

An imported definition is not automatically a scientifically faithful or fully validated replica of a paper form. Review and test the rendered form yourself. Heket currently relies on the browser form renderer for record-entry validation; this is not a guarantee of server-side validation of direct API submissions.

## Refine a form

If the form needs adjustment, give your AI assistant the existing JSON and explain what should change. For example:

- Make water temperature optional.
- Remove the default selection for calling intensity.
- Include the pond name in the observation summary.

Ask the assistant to follow the specification, retain the title if this is a revision of the same form, preserve unrelated fields and increment the definition version from its current value. New definitions begin at `1.00`.

Heket identifies duplicate imports by title and version, not filename. Importing the same title and version again is ignored. Importing a new version with the same title disables previous definitions with that title and enables the newly imported definition. Existing records remain associated with the definition used to create them; importing a revision does not migrate their data. Keep copies of your definitions and test revisions before use.

## Boundaries

This feature provides structured local record collection and management. It is not an automatic submission mechanism for external monitoring programs. Reproducing a survey form in Heket does not submit an observation to the organization that published it, nor does it establish compliance with that organization's protocol.

Your organization remains responsible for deciding what to collect and how to manage and protect its information.
