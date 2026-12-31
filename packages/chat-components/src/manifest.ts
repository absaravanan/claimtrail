export const dynamicFormManifest = {
  name: "common:dynamic-form",
  aliases: ["dynamic_form"],
  service: "common",
  description:
    "Server-driven dynamic form supporting text, textarea, number, select, multiselect, checkbox, radio, approval, media_approval, todo_list, and file upload fields",
  containerStyle: {
    display: "flex" as const,
    position: "relative" as const,
    width: "100%",
  },
} as const;

export const spreadsheetEditorManifest = {
  name: "common:spreadsheet-editor",
  aliases: ["spreadsheet_editor"],
  service: "common",
  description: "Standalone spreadsheet editor for human review and editing of CSV/XLSX files",
  containerStyle: {
    display: "flex" as const,
    position: "relative" as const,
    width: "100%",
  },
} as const;
