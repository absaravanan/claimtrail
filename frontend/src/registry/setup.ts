import { registry } from './ComponentRegistry';
import type { ChatComponentProps, ComponentRegistryEntry } from 'chat-component-types';
import { createElement } from 'react';
import { ThreeDDisplayComponent } from '../components/chat/ThreeDDisplayComponent';

import {
  DynamicForm,
  dynamicFormManifest,
  SpreadsheetEditor,
  spreadsheetEditorManifest,
} from 'chat-components';

type SpreadsheetRegistryProps = ChatComponentProps & {
  messageId?: string;
  onFileUpload?: (
    formData: FormData,
    onProgress?: (percent: number) => void,
  ) => Promise<{ status: string; data?: { download_url: string } }>;
  apiUrl?: (path: string) => string;
};

function SpreadsheetRegistryComponent(props: SpreadsheetRegistryProps) {
  return createElement(SpreadsheetEditor, {
    workspaceId: props.workspaceId,
    conversationId: props.conversationId,
    messageId: props.messageId ?? '',
    submitted: props.submitted,
    submittedValues: props.submittedValues,
    uiProps: props.uiProps,
    onSubmit: async (values, msg) => {
      await props.onSubmit(values, msg);
    },
    onFileUpload: props.onFileUpload,
    apiUrl: props.apiUrl,
  });
}

registry.register({
  ...dynamicFormManifest,
  aliases: [...(dynamicFormManifest.aliases ?? [])],
  type: 'react',
  component: DynamicForm,
  containerStyle: {
    ...(dynamicFormManifest.containerStyle ?? {}),
    width: '100%',
  },
});

registry.register({
  name: 'display_3d',
  aliases: ['display_3d_ui_component'],
  service: 'rfq',
  type: 'react',
  component: ThreeDDisplayComponent as ComponentRegistryEntry['component'],
  containerStyle: { width: '100%' },
});

registry.register({
  ...spreadsheetEditorManifest,
  aliases: [...(spreadsheetEditorManifest.aliases ?? [])],
  type: 'react',
  component: SpreadsheetRegistryComponent as ComponentRegistryEntry['component'],
  containerStyle: {
    ...(spreadsheetEditorManifest.containerStyle ?? {}),
    width: '100%',
  },
});
