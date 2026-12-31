import { useEffect, useRef, useState } from "react";
import { Button } from "./ui/button";
import { SpreadsheetField, buildSpreadsheetSubmissionValue } from "./SpreadsheetField";
import type { SpreadsheetFieldConfig, SpreadsheetWorkingValue } from "./SpreadsheetField";
import { CheckCircle, FileSpreadsheet, Loader2 } from "lucide-react";

const FIELD_ID = "spreadsheet";

interface SpreadsheetEditorProps {
  workspaceId: string;
  conversationId: string;
  messageId: string;
  submitted?: boolean;
  submittedValues?: Record<string, unknown>;
  uiProps: Record<string, unknown>;
  onSubmit: (values: Record<string, unknown>, msg?: string) => Promise<void>;
  onFileUpload?: (
    formData: FormData,
    onProgress?: (percent: number) => void,
  ) => Promise<{ status: string; data?: { download_url: string } }>;
  apiUrl?: (path: string) => string;
}

export function SpreadsheetEditor({
  workspaceId,
  conversationId,
  messageId,
  submitted,
  submittedValues,
  uiProps,
  onSubmit,
  onFileUpload,
  apiUrl,
}: SpreadsheetEditorProps) {
  const [workingValue, setWorkingValue] = useState<SpreadsheetWorkingValue | null>(null);
  const workingValueRef = useRef<SpreadsheetWorkingValue | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isSubmitted, setIsSubmitted] = useState(submitted ?? false);
  const [submittedData, setSubmittedData] = useState<Record<string, unknown> | null>(
    submittedValues ?? null,
  );

  const config: SpreadsheetFieldConfig = {
    source_name: (uiProps.source_name as string) || "spreadsheet",
    file_type: (uiProps.file_type as "csv" | "excel") || "csv",
    source_url: uiProps.source_url as string | undefined,
    source_path: uiProps.source_path as string | undefined,
    instructions: uiProps.instructions as string | undefined,
    allow_notes: uiProps.allow_notes !== false,
    notes_label: uiProps.notes_label as string | undefined,
    notes_placeholder: uiProps.notes_placeholder as string | undefined,
  };

  useEffect(() => {
    setIsSubmitted(submitted ?? false);
  }, [submitted]);

  useEffect(() => {
    setSubmittedData(submittedValues ?? null);
  }, [submittedValues]);

  const sourceName = config.source_name || "spreadsheet";

  const getSubmittedSummary = (data: Record<string, unknown> | null) => {
    const changedCells = Array.isArray(data?.changed_cells) ? data.changed_cells.length : 0;
    const changedLabel =
      changedCells > 0
        ? `${changedCells} cell${changedCells === 1 ? "" : "s"} changed`
        : "No cell changes";
    const summary =
      typeof data?.edit_summary === "string" && data.edit_summary.trim().length > 0
        ? data.edit_summary.trim()
        : `Reviewed "${sourceName}".`;
    const submittedFileName =
      typeof data?.edited_file_name === "string" && data.edited_file_name.trim().length > 0
        ? data.edited_file_name.trim()
        : undefined;
    const userNotes =
      typeof data?.user_notes === "string" && data.user_notes.trim().length > 0
        ? data.user_notes.trim()
        : undefined;

    return { changedLabel, summary, submittedFileName, userNotes };
  };

  const handleSubmit = async () => {
    const wv = workingValueRef.current;
    if (!wv || !onFileUpload) return;
    setIsSubmitting(true);
    setError(null);
    try {
      const submission = await buildSpreadsheetSubmissionValue(config, wv, onFileUpload);
      await onSubmit(submission as unknown as Record<string, unknown>, "Spreadsheet submitted.");
      setSubmittedData(submission as unknown as Record<string, unknown>);
      setIsSubmitted(true);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to submit spreadsheet.";
      setError(msg);
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleCancel = async () => {
    await onSubmit({ cancelled: true }, "User cancelled spreadsheet edit.");
    setSubmittedData({ cancelled: true });
    setIsSubmitted(true);
  };

  const canSubmit =
    workingValue?.xlsxWorkbook != null && onFileUpload != null;

  if (isSubmitted) {
    const wasCancelled = submittedData?.cancelled === true;
    const { changedLabel, summary, submittedFileName, userNotes } = getSubmittedSummary(submittedData);

    return (
      <div className="w-fit max-w-full py-2 animate-in fade-in duration-300">
        <div
          className={`rounded-md border p-2.5 flex items-start gap-2 ${
            wasCancelled
              ? "bg-amber-50/50 border-amber-200"
              : "bg-emerald-50/50 border-emerald-200"
          } dark:bg-muted/20 dark:border-border`}
        >
          <div className={`mt-px ${wasCancelled ? "text-amber-500" : "text-emerald-500"}`}>
            <CheckCircle className="w-4 h-4" />
          </div>
          <div className="flex-1 min-w-0">
            <p className="text-xs font-medium leading-tight">
              {wasCancelled ? "Cancelled" : "Submitted"}{sourceName ? ` — ${sourceName}` : ""}
            </p>
            {!wasCancelled && (
              <div className="mt-1 space-y-1">
                <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                  <FileSpreadsheet className="w-3 h-3" />
                  <span className="truncate">{submittedFileName ?? sourceName}</span>
                </div>
                <p className="text-[11px] text-foreground/80 leading-snug">{summary}</p>
                <p className="text-[11px] text-muted-foreground">{changedLabel}</p>
                {userNotes && (
                  <p className="text-[11px] text-muted-foreground italic">
                    &ldquo;{userNotes}&rdquo;
                  </p>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <SpreadsheetField
        workspaceId={workspaceId}
        conversationId={conversationId}
        messageId={messageId}
        fieldId={FIELD_ID}
        config={config}
        value={workingValue ?? undefined}
        onFileUpload={onFileUpload}
        apiUrl={apiUrl}
        onChange={(next) => { workingValueRef.current = next; setWorkingValue(next); }}
      />

      {error && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 p-2 text-sm text-destructive">
          {error}
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          onClick={handleSubmit}
          disabled={!canSubmit || isSubmitting}
          className="gap-2"
        >
          {isSubmitting ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              Submitting...
            </>
          ) : (
            "Submit edited spreadsheet"
          )}
        </Button>
        <Button type="button" variant="outline" onClick={handleCancel} disabled={isSubmitting}>
          Cancel
        </Button>
      </div>
    </div>
  );
}
