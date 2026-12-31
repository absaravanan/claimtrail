import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  Columns3,
  Download,
  FileSpreadsheet,
  Maximize2,
  X,
} from "lucide-react";
import { Spreadsheet, Worksheet } from "@jspreadsheet-ce/react";
import * as XLSX from "xlsx";

import "jspreadsheet-ce/dist/jspreadsheet.css";
import "jsuites/dist/jsuites.css";

import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Textarea } from "./ui/textarea";

const PAGE_SIZE = 500;

export interface SpreadsheetChangedCell {
  sheet: string;
  row: number;
  column: string;
  column_index: number;
  old_value: string;
  new_value: string;
}

export interface SpreadsheetSheetSummary {
  sheet: string;
  changed_cells: number;
  added_rows: number;
  removed_rows: number;
}

export interface SpreadsheetFieldConfig {
  source_name?: string;
  file_type?: "csv" | "excel";
  source_url?: string;
  source_path?: string;
  source_kind?: "url" | "path";
  instructions?: string;
  editable?: boolean;
  allow_notes?: boolean;
  notes_label?: string;
  notes_placeholder?: string;
  submit_file_name?: string;
  workbook?: unknown;
}

export interface EditDiffEntry {
  sheet: number;
  row: number;
  col: number;
  value: string;
}

export interface SpreadsheetWorkingValue {
  xlsxWorkbook: XLSX.WorkBook | null;
  editOverlay: Map<string, string>;
  user_notes: string;
  sourceUrl: string | null;
  sourceName: string;
  fileType: "csv" | "excel";
  draftSavedAt?: string;
  lastSavedOverlaySize?: number;
  lastSavedUserNotes?: string;
}

export interface SpreadsheetSubmissionValue {
  edited_file_url: string;
  edited_file_name: string;
  file_type: "csv" | "excel";
  edit_summary: string;
  changed_cells: SpreadsheetChangedCell[];
  sheet_summaries: SpreadsheetSheetSummary[];
  user_notes?: string;
}

interface SpreadsheetFieldProps {
  workspaceId: string;
  conversationId: string;
  messageId?: string;
  fieldId: string;
  config?: SpreadsheetFieldConfig;
  value?: SpreadsheetWorkingValue;
  onFileUpload?: FileUploadFn;
  apiUrl?: (path: string) => string;
  onChange: (value: SpreadsheetWorkingValue) => void;
}

type FileUploadFn = (
  formData: FormData,
  onProgress?: (percent: number) => void,
) => Promise<{ status: string; data?: { download_url: string } }>;

interface SourceMetadataResponse {
  source_url: string | null;
  source_path: string | null;
  source_name: string;
  file_type: "csv" | "excel";
  source_kind: "url" | "path";
  draft: {
    has_draft: boolean;
    edit_diffs: EditDiffEntry[];
    user_notes: string;
    saved_at: string | null;
  };
}

function overlayKey(sheetIndex: number, row: number, col: number): string {
  return `${sheetIndex}:${row}:${col}`;
}

function overlayToEditDiffs(overlay: Map<string, string>): EditDiffEntry[] {
  const diffs: EditDiffEntry[] = [];
  for (const [key, value] of overlay) {
    const [s, r, c] = key.split(":").map(Number);
    diffs.push({ sheet: s, row: r, col: c, value });
  }
  return diffs;
}

function editDiffsToOverlay(diffs: EditDiffEntry[]): Map<string, string> {
  const map = new Map<string, string>();
  for (const d of diffs) {
    map.set(overlayKey(d.sheet, d.row, d.col), d.value);
  }
  return map;
}

function cellString(value: unknown): string {
  if (value === null || value === undefined) return "";
  return String(value);
}

function getSheetAOA(wb: XLSX.WorkBook, sheetIndex: number): string[][] {
  const sheetName = wb.SheetNames[sheetIndex];
  if (!sheetName) return [];
  const ws = wb.Sheets[sheetName];
  if (!ws) return [];
  const raw: unknown[][] = XLSX.utils.sheet_to_json(ws, {
    header: 1,
    raw: false,
    defval: "",
  });
  return raw.map((row) => row.map(cellString));
}

function getPageMergeCells(
  wb: XLSX.WorkBook,
  sheetIndex: number,
  pageStart: number,
  pageRowCount: number,
): Record<string, [number, number]> | undefined {
  const sheetName = wb.SheetNames[sheetIndex];
  if (!sheetName) return undefined;
  const ws = wb.Sheets[sheetName];
  if (!ws?.["!merges"]?.length) return undefined;

  const pageEnd = pageStart + pageRowCount;
  const result: Record<string, [number, number]> = {};

  for (const merge of ws["!merges"]) {
    // Row 0 in the sheet is treated as our header; data rows start at XLSX row 1.
    // Convert to 0-indexed data row: dataRow = xlsxRow - 1
    const dataStart = merge.s.r - 1;
    const dataEnd = merge.e.r - 1;

    // Skip merges entirely within the header row
    if (merge.e.r < 1) continue;

    // Only include merges whose anchor starts on this page
    if (dataStart < pageStart || dataStart >= pageEnd) continue;

    const clippedEnd = Math.min(dataEnd, pageEnd - 1);
    const colspan = merge.e.c - merge.s.c + 1;
    const rowspan = clippedEnd - dataStart + 1;

    if (colspan <= 1 && rowspan <= 1) continue;

    const pageRow = dataStart - pageStart;
    const colLetter = XLSX.utils.encode_col(merge.s.c);
    const cellRef = `${colLetter}${pageRow + 1}`;
    result[cellRef] = [colspan, rowspan];
  }

  return Object.keys(result).length > 0 ? result : undefined;
}

function createSafeFileName(sourceName: string, fileType: "csv" | "excel"): string {
  const trimmed = (sourceName || "spreadsheet").trim();
  const clean = trimmed.replace(/[^a-zA-Z0-9._-]+/g, "_");
  const hasExcelExt = /\.(xlsx|xls)$/i.test(clean);
  const hasCsvExt = /\.csv$/i.test(clean);

  if (fileType === "csv") {
    if (hasCsvExt) return clean.replace(/\.csv$/i, "_edited.csv");
    return `${clean || "spreadsheet"}_edited.csv`;
  }
  if (hasExcelExt) return clean.replace(/\.(xlsx|xls)$/i, "_edited.xlsx");
  return `${clean || "spreadsheet"}_edited.xlsx`;
}

function buildSpreadsheetFieldApiPath(
  workspaceId: string,
  conversationId: string,
  messageId: string,
  fieldId: string,
  suffix: "source" | "draft" | "file",
): string {
  return `/conversations/${encodeURIComponent(
    conversationId,
  )}/messages/${encodeURIComponent(messageId)}/spreadsheet-fields/${encodeURIComponent(
    fieldId,
  )}/${suffix}?workspace_id=${encodeURIComponent(workspaceId)}`;
}

async function fetchSourceMetadata(
  workspaceId: string,
  conversationId: string,
  messageId: string,
  fieldId: string,
  apiUrlFn?: (path: string) => string,
): Promise<SourceMetadataResponse> {
  const path = buildSpreadsheetFieldApiPath(workspaceId, conversationId, messageId, fieldId, "source");
  const url = apiUrlFn ? apiUrlFn(path) : path;

  const MAX_RETRIES = 4;
  const RETRY_DELAYS = [1000, 2000, 3000, 4000];

  for (let attempt = 0; attempt <= MAX_RETRIES; attempt++) {
    const response = await fetch(url, { credentials: "include" });
    const payload = (await response.json()) as {
      data?: SourceMetadataResponse;
      detail?: string;
      message?: string;
    };

    if (response.status === 404 && attempt < MAX_RETRIES) {
      await new Promise((r) => setTimeout(r, RETRY_DELAYS[attempt]));
      continue;
    }

    if (!response.ok || !payload.data) {
      throw new Error(payload.detail || payload.message || "Failed to load spreadsheet metadata.");
    }
    return payload.data;
  }

  throw new Error("Failed to load spreadsheet metadata after retries.");
}

async function fetchAndParseFile(
  fileUrl: string,
): Promise<XLSX.WorkBook> {
  const response = await fetch(fileUrl, { credentials: "include" });
  if (!response.ok) throw new Error(`Failed to download spreadsheet file (${response.status})`);
  const buffer = await response.arrayBuffer();
  return XLSX.read(new Uint8Array(buffer), { type: "array", raw: false });
}

async function saveDraftDiffs(
  workspaceId: string,
  conversationId: string,
  messageId: string,
  fieldId: string,
  editDiffs: EditDiffEntry[],
  userNotes: string,
  apiUrlFn?: (path: string) => string,
): Promise<void> {
  const path = buildSpreadsheetFieldApiPath(workspaceId, conversationId, messageId, fieldId, "draft");
  const url = apiUrlFn ? apiUrlFn(path) : path;
  const response = await fetch(url, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      edit_diffs: editDiffs,
      user_notes: userNotes,
      saved_at: new Date().toISOString(),
    }),
  });
  if (!response.ok) {
    let msg = "Failed to save draft.";
    try {
      const p = (await response.json()) as { detail?: string; message?: string };
      msg = p.detail || p.message || msg;
    } catch { /* ignore */ }
    throw new Error(msg);
  }
}

export function createInitialSpreadsheetValue(
  config?: SpreadsheetFieldConfig,
): SpreadsheetWorkingValue {
  return {
    xlsxWorkbook: null,
    editOverlay: new Map(),
    user_notes: "",
    sourceUrl: config?.source_url ?? null,
    sourceName: config?.source_name || "spreadsheet",
    fileType: config?.file_type || "csv",
  };
}

export function getSpreadsheetFieldStatusText(value: unknown): string | null {
  if (!value || typeof value !== "object") return null;
  const obj = value as Record<string, unknown>;
  if (typeof obj.edit_summary === "string" && obj.edit_summary.trim().length > 0) {
    return obj.edit_summary;
  }
  const wb = obj.xlsxWorkbook as XLSX.WorkBook | null | undefined;
  if (!wb?.SheetNames?.length) return null;
  return `${obj.sourceName || "spreadsheet"}: ${wb.SheetNames.length} sheet${
    wb.SheetNames.length === 1 ? "" : "s"
  } ready for review`;
}

function readCellString(ws: XLSX.WorkSheet, r: number, c: number): string {
  const ref = XLSX.utils.encode_cell({ r, c });
  const cell = ws[ref] as { w?: string; v?: unknown } | undefined;
  if (!cell) return "";
  if (typeof cell.w === "string") return cell.w;
  if (cell.v === null || cell.v === undefined) return "";
  return String(cell.v);
}

function getHeaderRow(ws: XLSX.WorkSheet): string[] {
  const range = ws["!ref"] ? XLSX.utils.decode_range(ws["!ref"]) : null;
  if (!range) return [];
  const headers: string[] = [];
  for (let c = range.s.c; c <= range.e.c; c++) {
    headers.push(readCellString(ws, range.s.r, c));
  }
  return headers;
}

export async function buildSpreadsheetSubmissionValue(
  _config: SpreadsheetFieldConfig | undefined,
  value: unknown,
  onFileUpload?: FileUploadFn,
): Promise<SpreadsheetSubmissionValue> {
  if (!value || typeof value !== "object") {
    throw new Error("Spreadsheet field has no editable value to submit.");
  }
  if (!onFileUpload) {
    throw new Error("Spreadsheet upload is unavailable in this chat host.");
  }

  const wv = value as SpreadsheetWorkingValue;
  const wb = wv.xlsxWorkbook;
  if (!wb) {
    throw new Error("Spreadsheet field is still loading and cannot be submitted yet.");
  }

  const sourceName = wv.sourceName || "spreadsheet";
  const fileType = wv.fileType || "csv";
  const fileName = createSafeFileName(sourceName, fileType);
  const overlay = wv.editOverlay;

  const changedCells: SpreadsheetChangedCell[] = [];
  const sheetSummaries: SpreadsheetSheetSummary[] = [];

  // Clone workbook structure; shallow-copy each worksheet so edits don't mutate the live wb
  const editedWb: XLSX.WorkBook = {
    SheetNames: [...wb.SheetNames],
    Sheets: {},
    Props: wb.Props,
    Custprops: wb.Custprops,
    Workbook: wb.Workbook,
  };
  for (const name of wb.SheetNames) {
    editedWb.Sheets[name] = Object.assign({}, wb.Sheets[name]);
  }

  // Group overlay entries by sheet index for efficient iteration
  const perSheet = new Map<number, { r: number; c: number; val: string }[]>();
  for (const [key, val] of overlay) {
    const parts = key.split(":");
    const si = Number(parts[0]);
    const r = Number(parts[1]);
    const c = Number(parts[2]);
    if (!perSheet.has(si)) perSheet.set(si, []);
    perSheet.get(si)!.push({ r, c, val });
  }

  for (let si = 0; si < editedWb.SheetNames.length; si++) {
    const sheetName = editedWb.SheetNames[si];
    const ws = editedWb.Sheets[sheetName];
    const headers = getHeaderRow(ws);
    const edits = perSheet.get(si) || [];
    let changedCount = 0;

    for (const { r, c, val } of edits) {
      // overlay row is 0-indexed data row; XLSX row = r + 1 (row 0 is header)
      const xlsxRow = r + 1;
      const oldVal = readCellString(ws, xlsxRow, c);
      if (oldVal === val) continue;

      changedCount++;
      changedCells.push({
        sheet: sheetName,
        row: r + 2,
        column: headers[c] || `Column ${c + 1}`,
        column_index: c + 1,
        old_value: oldVal,
        new_value: val,
      });

      const cellRef = XLSX.utils.encode_cell({ r: xlsxRow, c });
      ws[cellRef] = { t: "s", v: val } as XLSX.CellObject;

      // Extend sheet range if the edited cell is outside the current range
      if (ws["!ref"]) {
        const range = XLSX.utils.decode_range(ws["!ref"]);
        let expanded = false;
        if (xlsxRow > range.e.r) { range.e.r = xlsxRow; expanded = true; }
        if (c > range.e.c) { range.e.c = c; expanded = true; }
        if (expanded) ws["!ref"] = XLSX.utils.encode_range(range);
      }
    }

    sheetSummaries.push({
      sheet: sheetName,
      changed_cells: changedCount,
      added_rows: 0,
      removed_rows: 0,
    });
  }

  const bookType = fileType === "csv" ? "csv" : "xlsx";
  let blob: Blob;
  if (fileType === "csv") {
    const csvText = XLSX.utils.sheet_to_csv(editedWb.Sheets[editedWb.SheetNames[0]]);
    blob = new Blob([csvText], { type: "text/csv;charset=utf-8" });
  } else {
    const bytes = XLSX.write(editedWb, { bookType, type: "array" });
    blob = new Blob([bytes], {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    });
  }

  const formData = new FormData();
  formData.append("file", new File([blob], fileName, { type: blob.type }));
  const uploadResult = await onFileUpload(formData);
  if (uploadResult.status !== "SUCCESS" || !uploadResult.data?.download_url) {
    throw new Error("Failed to upload the edited spreadsheet.");
  }

  const touchedSheets = sheetSummaries.filter((s) => s.changed_cells > 0);
  let editSummary: string;
  if (changedCells.length === 0) {
    editSummary = `Reviewed "${sourceName}" and re-uploaded it without changing any cell values.`;
  } else {
    const parts = touchedSheets.map(
      (s) => `${s.sheet} (${s.changed_cells} cell${s.changed_cells === 1 ? "" : "s"})`,
    );
    editSummary = `Updated ${changedCells.length} cell${
      changedCells.length === 1 ? "" : "s"
    } in "${sourceName}" across ${touchedSheets.length} sheet${
      touchedSheets.length === 1 ? "" : "s"
    }: ${parts.join(", ")}.`;
  }

  return {
    edited_file_url: uploadResult.data.download_url,
    edited_file_name: fileName,
    file_type: fileType,
    edit_summary: editSummary,
    changed_cells: changedCells,
    sheet_summaries: sheetSummaries,
    user_notes: wv.user_notes?.trim() || undefined,
  };
}

export function SpreadsheetField({
  workspaceId,
  conversationId,
  messageId,
  fieldId,
  config,
  value,
  apiUrl: apiUrlFn,
  onChange,
}: SpreadsheetFieldProps) {
  const [xlsxWorkbook, setXlsxWorkbook] = useState<XLSX.WorkBook | null>(
    value?.xlsxWorkbook ?? null,
  );
  const [editOverlay, setEditOverlay] = useState<Map<string, string>>(
    () => value?.editOverlay ?? new Map(),
  );
  const [userNotes, setUserNotes] = useState(value?.user_notes ?? "");
  const [isLoading, setIsLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const [saveError, setSaveError] = useState<string | null>(null);
  const [density, setDensity] = useState<"compact" | "comfortable">("compact");
  const [isPreviewOpen, setIsPreviewOpen] = useState(false);
  const [activeSheetIndex, setActiveSheetIndex] = useState(0);
  const [currentPage, setCurrentPage] = useState(0);

  const sourceNameRef = useRef(config?.source_name || "spreadsheet");
  const fileTypeRef = useRef<"csv" | "excel">(config?.file_type || "csv");
  const sourceUrlRef = useRef<string | null>(config?.source_url ?? null);
  const hasLoadedRef = useRef(false);
  const resolvedFileUrlRef = useRef<string | null>(null);
  const autosaveTimerRef = useRef<number | null>(null);
  const saveRequestIdRef = useRef(0);
  const lastSavedOverlaySizeRef = useRef(value?.lastSavedOverlaySize ?? 0);
  const lastSavedUserNotesRef = useRef(value?.lastSavedUserNotes ?? "");

  const sheetNames = xlsxWorkbook?.SheetNames ?? [];
  const sheetCount = sheetNames.length;
  const allowNotes = config?.allow_notes !== false;
  const sourceName = sourceNameRef.current;
  const fileType = fileTypeRef.current;
  const isEditable = config?.editable !== false;
  const columnWidth = density === "compact" ? 90 : 160;

  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;

  const emitChange = useCallback(
    (wb: XLSX.WorkBook | null, overlay: Map<string, string>, notes: string) => {
      onChangeRef.current({
        xlsxWorkbook: wb,
        editOverlay: new Map(overlay),
        user_notes: notes,
        sourceUrl: sourceUrlRef.current,
        sourceName: sourceNameRef.current,
        fileType: fileTypeRef.current,
        lastSavedOverlaySize: lastSavedOverlaySizeRef.current,
        lastSavedUserNotes: lastSavedUserNotesRef.current,
      });
    },
    [],
  );

  // Sync working state to parent whenever it changes
  useEffect(() => {
    if (!xlsxWorkbook) return;
    emitChange(xlsxWorkbook, editOverlay, userNotes);
  }, [xlsxWorkbook, editOverlay, userNotes, emitChange]);

  // --- Loading effect: fetch metadata then raw file ---
  useEffect(() => {
    if (hasLoadedRef.current) return;
    if (xlsxWorkbook) return;
    if (!workspaceId || !conversationId || !messageId || !fieldId) return;

    let cancelled = false;
    hasLoadedRef.current = true;
    setIsLoading(true);
    setLoadError(null);

    (async () => {
      const meta = await fetchSourceMetadata(
        workspaceId, conversationId, messageId, fieldId, apiUrlFn,
      );

      if (cancelled) return;

      sourceNameRef.current = meta.source_name || sourceName;
      fileTypeRef.current = meta.file_type || fileType;

      let fileUrl: string;
      if (meta.source_url) {
        fileUrl = meta.source_url;
        sourceUrlRef.current = meta.source_url;
      } else if (meta.source_path) {
        const proxyPath = buildSpreadsheetFieldApiPath(
          workspaceId, conversationId, messageId, fieldId, "file",
        );
        fileUrl = apiUrlFn ? apiUrlFn(proxyPath) : proxyPath;
      } else {
        throw new Error("No source URL or path available for this spreadsheet.");
      }

      resolvedFileUrlRef.current = fileUrl;

      const wb = await fetchAndParseFile(fileUrl);
      if (cancelled) return;

      let overlay = new Map<string, string>();
      let notes = "";
      if (meta.draft.has_draft) {
        overlay = editDiffsToOverlay(meta.draft.edit_diffs || []);
        notes = meta.draft.user_notes || "";
        lastSavedOverlaySizeRef.current = overlay.size;
        lastSavedUserNotesRef.current = notes;
      }

      setXlsxWorkbook(wb);
      setEditOverlay(overlay);
      setUserNotes(notes);
      setSaveState(meta.draft.has_draft ? "saved" : "idle");
    })().catch((err: unknown) => {
      if (cancelled) return;
      hasLoadedRef.current = false;
      setLoadError(err instanceof Error ? err.message : "Failed to load spreadsheet.");
    }).finally(() => {
      if (!cancelled) setIsLoading(false);
    });

    return () => {
      cancelled = true;
      hasLoadedRef.current = false;
    };
  }, [workspaceId, conversationId, messageId, fieldId]);

  // --- Autosave: lightweight POST of edit diffs ---
  useEffect(() => {
    if (!xlsxWorkbook) return;
    if (!workspaceId || !conversationId || !messageId || !fieldId) return;

    const overlayChanged = editOverlay.size !== lastSavedOverlaySizeRef.current;
    const notesChanged = userNotes !== lastSavedUserNotesRef.current;
    if (!overlayChanged && !notesChanged) return;

    if (autosaveTimerRef.current) window.clearTimeout(autosaveTimerRef.current);

    autosaveTimerRef.current = window.setTimeout(async () => {
      const requestId = ++saveRequestIdRef.current;
      try {
        setSaveState("saving");
        setSaveError(null);

        const diffs = overlayToEditDiffs(editOverlay);
        await saveDraftDiffs(
          workspaceId, conversationId, messageId, fieldId,
          diffs, userNotes, apiUrlFn,
        );

        if (requestId !== saveRequestIdRef.current) return;
        lastSavedOverlaySizeRef.current = editOverlay.size;
        lastSavedUserNotesRef.current = userNotes;
        setSaveState("saved");
      } catch (err: unknown) {
        if (requestId !== saveRequestIdRef.current) return;
        setSaveState("error");
        setSaveError(err instanceof Error ? err.message : "Autosave failed.");
      }
    }, 1200);

    return () => {
      if (autosaveTimerRef.current) {
        window.clearTimeout(autosaveTimerRef.current);
        autosaveTimerRef.current = null;
      }
    };
  }, [editOverlay, userNotes, xlsxWorkbook, workspaceId, conversationId, messageId, fieldId, apiUrlFn]);

  // --- Reset page on sheet change ---
  useEffect(() => {
    setCurrentPage(0);
  }, [activeSheetIndex]);

  useEffect(() => {
    if (!sheetCount) {
      setActiveSheetIndex(0);
      return;
    }
    setActiveSheetIndex((cur) => Math.min(cur, sheetCount - 1));
  }, [sheetCount]);

  // --- Extract current page rows ---
  const { headers, pageRows, totalRows, totalPages, mergeCells } = useMemo(() => {
    if (!xlsxWorkbook || !sheetCount) {
      return { headers: [] as string[], pageRows: [] as string[][], totalRows: 0, totalPages: 0, mergeCells: undefined };
    }
    const aoa = getSheetAOA(xlsxWorkbook, activeSheetIndex);
    const hdr = aoa[0] || [];
    const dataRows = aoa.slice(1);
    const total = dataRows.length;
    const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
    const start = currentPage * PAGE_SIZE;
    const slice = dataRows.slice(start, start + PAGE_SIZE);

    const merged = slice.map((row, ri) => {
      const absRow = start + ri;
      return row.map((cell, ci) => {
        const k = overlayKey(activeSheetIndex, absRow, ci);
        return editOverlay.has(k) ? editOverlay.get(k)! : cell;
      });
    });

    const merges = getPageMergeCells(xlsxWorkbook, activeSheetIndex, start, slice.length);

    return { headers: hdr, pageRows: merged, totalRows: total, totalPages: pages, mergeCells: merges };
  }, [xlsxWorkbook, activeSheetIndex, currentPage, editOverlay, sheetCount]);

  const mergeCount = mergeCells ? Object.keys(mergeCells).length : 0;
  const worksheetStructureKey = useMemo(
    () => `${activeSheetIndex}:${headers.length}:${pageRows.length}:${currentPage}:${mergeCount}`,
    [activeSheetIndex, headers.length, pageRows.length, currentPage, mergeCount],
  );

  const inlineSpreadsheetRef = useMemo(
    () => ({ current: null as unknown }),
    [density, worksheetStructureKey],
  );
  const previewSpreadsheetRef = useMemo(
    () => ({ current: null as unknown }),
    [density, worksheetStructureKey, isPreviewOpen],
  );

  // --- Cell edit handler (ref-based so jspreadsheet's stale closure always calls latest) ---
  const handleCellChangeRef = useRef(
    (_colIndex: number, _rowIndex: number, _cellValue: unknown) => {},
  );
  handleCellChangeRef.current = (colIndex: number, rowIndex: number, cellValue: unknown) => {
    const absoluteRow = currentPage * PAGE_SIZE + rowIndex;
    const key = overlayKey(activeSheetIndex, absoluteRow, colIndex);
    setEditOverlay((prev) => {
      const next = new Map(prev);
      next.set(key, cellString(cellValue));
      return next;
    });
  };

  const handleNotesChange = useCallback(
    (notes: string) => {
      setUserNotes(notes);
    },
    [],
  );

  const handleDownload = useCallback(async () => {
    const url = resolvedFileUrlRef.current;
    if (!url) return;
    try {
      const response = await fetch(url, { credentials: "include" });
      if (!response.ok) throw new Error(`Download failed (${response.status})`);
      const blob = await response.blob();
      const objectUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objectUrl;
      a.download = sourceNameRef.current || "spreadsheet";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(objectUrl);
    } catch {
      window.open(url, "_blank");
    }
  }, []);

  // --- Escape to close preview ---
  useEffect(() => {
    if (!isPreviewOpen) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setIsPreviewOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [isPreviewOpen]);

  if (!config) {
    return (
      <div className="rounded-lg border border-amber-200 bg-amber-50/60 p-3 text-xs text-amber-900 dark:border-amber-900/40 dark:bg-amber-950/20 dark:text-amber-200">
        Spreadsheet configuration is unavailable for this form field.
      </div>
    );
  }

  const saveStatusText =
    saveState === "saving"
      ? "Saving draft..."
      : saveState === "saved"
        ? "All changes saved"
        : saveState === "error"
          ? saveError || "Autosave failed"
          : editOverlay.size > 0
            ? "Autosave will sync after you pause typing"
            : "";

  const pageStart = currentPage * PAGE_SIZE + 1;
  const pageEnd = Math.min((currentPage + 1) * PAGE_SIZE, totalRows);

  const renderPagination = () => {
    if (totalPages <= 1) return null;
    return (
      <div className="mt-1.5 flex items-center justify-center gap-2 text-[11px] text-muted-foreground">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-6 w-6 p-0"
          disabled={currentPage === 0}
          onClick={() => setCurrentPage((p) => Math.max(0, p - 1))}
        >
          <ChevronLeft className="h-3.5 w-3.5" />
        </Button>
        <span>
          Page {currentPage + 1} of {totalPages} (rows {pageStart.toLocaleString()}--{pageEnd.toLocaleString()} of{" "}
          {totalRows.toLocaleString()})
        </span>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-6 w-6 p-0"
          disabled={currentPage >= totalPages - 1}
          onClick={() => setCurrentPage((p) => Math.min(totalPages - 1, p + 1))}
        >
          <ChevronRight className="h-3.5 w-3.5" />
        </Button>
      </div>
    );
  };

  const renderSpreadsheet = (mode: "inline" | "preview", tableHeight: string) => {
    const isPreview = mode === "preview";
    const spreadsheetRef = isPreview ? previewSpreadsheetRef : inlineSpreadsheetRef;
    const densityClass =
      density === "compact" ? "spreadsheet-density-compact" : "spreadsheet-density-comfortable";

    if (!headers.length) return null;

    return (
      <div
        className={`rounded-lg border border-border bg-background p-2 spreadsheet-editor-wrapper ${isPreview ? "spreadsheet-editor-preview" : ""}`}
      >
        {sheetCount > 1 && (
          <div className="mb-2 flex flex-wrap gap-1 overflow-x-auto pb-1">
            {sheetNames.map((name, idx) => (
              <Button
                key={`${mode}-tab-${name}-${idx}`}
                type="button"
                variant={idx === activeSheetIndex ? "secondary" : "ghost"}
                size="sm"
                className="h-7 shrink-0 px-2.5 text-xs"
                onClick={() => setActiveSheetIndex(idx)}
              >
                {name || `Sheet ${idx + 1}`}
              </Button>
            ))}
          </div>
        )}
        <div className={`min-w-0 max-w-full ${densityClass} [&_.jexcel_tab]:text-xs`}>
          <Spreadsheet
            ref={spreadsheetRef}
            key={`${mode}-${density}-${worksheetStructureKey}`}
            toolbar={false}
          >
            <Worksheet
              key={`${mode}-ws-${worksheetStructureKey}`}
              worksheetId={sheetNames[activeSheetIndex] || `sheet-${activeSheetIndex + 1}`}
              worksheetName={sheetNames[activeSheetIndex] || `Sheet ${activeSheetIndex + 1}`}
              data={pageRows}
              mergeCells={mergeCells ?? {}}
              editable={!isPreview && isEditable}
              tableOverflow
              tableWidth="100%"
              tableHeight={tableHeight}
              minDimensions={[
                Math.max(headers.length, 1),
                Math.max(pageRows.length, 1),
              ]}
              columns={headers.map((header) => ({
                title: header,
                type: "text" as const,
                width: columnWidth,
              }))}
              onchange={
                isPreview
                  ? undefined
                  : (
                      _instance: unknown,
                      _cell: unknown,
                      x: string | number,
                      y: string | number,
                      nextValue: unknown,
                    ) => handleCellChangeRef.current(Number(x), Number(y), nextValue)
              }
            />
          </Spreadsheet>
        </div>
        <div className="mt-1.5 flex items-center justify-between gap-2 px-1 text-[11px] text-muted-foreground">
          <span>
            {totalRows.toLocaleString()} rows, {headers.length} columns
          </span>
          {sheetNames[activeSheetIndex] && (
            <span className="shrink-0">{sheetNames[activeSheetIndex]}</span>
          )}
        </div>
        {renderPagination()}
      </div>
    );
  };

  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-border bg-muted/20 p-3 space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="secondary" className="gap-1 text-xs font-normal">
              <FileSpreadsheet className="w-3 h-3" />
              {sourceName}
            </Badge>
            <Badge variant="outline" className="text-xs font-normal uppercase">
              {fileType}
            </Badge>
            {xlsxWorkbook && (
              <Badge variant="outline" className="text-xs font-normal">
                {sheetCount} sheet{sheetCount === 1 ? "" : "s"}
              </Badge>
            )}
            {saveStatusText && (
              <Badge
                variant={saveState === "error" ? "destructive" : "outline"}
                className="text-xs font-normal"
              >
                {saveStatusText}
              </Badge>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              variant={density === "compact" ? "secondary" : "outline"}
              size="sm"
              className="h-7 px-2.5 text-xs"
              onClick={() =>
                setDensity((cur) => (cur === "compact" ? "comfortable" : "compact"))
              }
            >
              <Columns3 className="h-3.5 w-3.5" />
              {density === "compact" ? "Comfortable" : "Compact"}
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-7 px-2.5 text-xs"
              onClick={() => setIsPreviewOpen(true)}
              disabled={!xlsxWorkbook}
            >
              <Maximize2 className="h-3.5 w-3.5" />
              Full Preview
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-7 px-2.5 text-xs"
              onClick={handleDownload}
              disabled={!xlsxWorkbook}
            >
              <Download className="h-3.5 w-3.5" />
              Download
            </Button>
          </div>
        </div>

        {config.instructions && (
          <p className="text-xs leading-relaxed text-foreground/80 whitespace-pre-wrap">
            {config.instructions}
          </p>
        )}

        {loadError && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/5 p-2 text-[11px] text-destructive">
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>{loadError}</span>
          </div>
        )}
      </div>

      {isLoading ? (
        <div className="rounded-lg border border-border bg-background p-6 text-center text-sm text-muted-foreground">
          Loading spreadsheet...
        </div>
      ) : xlsxWorkbook ? (
        <>
          {renderSpreadsheet("inline", "480px")}

          {isPreviewOpen && (
            <div className="fixed inset-0 z-[1000] bg-black/65 backdrop-blur-[1px] p-3 sm:p-6">
              <div className="mx-auto flex h-full w-full max-w-[96vw] flex-col rounded-xl border border-border bg-background shadow-2xl">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3">
                  <div className="min-w-0">
                    <div className="truncate text-sm font-semibold">{sourceName}</div>
                    <div className="text-xs text-muted-foreground">
                      Full-page preview. Press Escape to close.
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="h-8 px-2.5 text-xs"
                      onClick={() =>
                        setDensity((cur) => (cur === "compact" ? "comfortable" : "compact"))
                      }
                    >
                      <Columns3 className="h-3.5 w-3.5" />
                      {density === "compact" ? "Comfortable" : "Compact"}
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      className="h-8 px-2.5 text-xs"
                      onClick={() => setIsPreviewOpen(false)}
                    >
                      <X className="h-3.5 w-3.5" />
                      Close
                    </Button>
                  </div>
                </div>
                <div className="min-h-0 flex-1 overflow-hidden p-4">
                  {renderSpreadsheet("preview", "calc(100vh - 180px)")}
                </div>
              </div>
            </div>
          )}
        </>
      ) : (
        <div className="rounded-lg border border-amber-200 bg-amber-50/60 p-3 text-xs text-amber-900 dark:border-amber-900/40 dark:bg-amber-950/20 dark:text-amber-200">
          Spreadsheet data is unavailable for this form field.
        </div>
      )}

      {allowNotes && (
        <div className="space-y-1.5">
          <div className="text-xs font-medium">
            {config.notes_label || "Notes for the agent"}
          </div>
          <Textarea
            value={userNotes}
            onChange={(e) => handleNotesChange(e.target.value)}
            placeholder={
              config.notes_placeholder ||
              "Optional: explain what you changed or anything the agent should know."
            }
            className="bg-background min-h-[84px] w-full text-xs"
          />
        </div>
      )}
    </div>
  );
}
