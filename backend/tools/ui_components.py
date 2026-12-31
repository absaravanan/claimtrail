from typing import Annotated, Sequence, TypedDict
from langchain_core.tools import tool, InjectedToolCallId, InjectedToolArg
from langchain.tools import ToolRuntime
from typing import Dict, Any, Optional, List, Literal
from langgraph.types import Command
from pydantic import BaseModel, Field
import uuid
from langchain_core.messages import ToolMessage

import asyncio
from langchain_tavily import TavilySearch
import logging
import requests
from langchain_core.tools import tool
import json
import uuid
import os
import base64
import traceback
import time
from io import BytesIO
from fastapi import HTTPException
from pydantic import BaseModel, Field
from pydantic.fields import FieldInfo
import os
from typing import Dict, Any, Optional, List, Literal
from fastapi import HTTPException, APIRouter
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
import requests
from urllib.parse import urljoin
from utils.models import chat_model
from langgraph.types import Command
from langchain_core.messages import AIMessage
from typing import Literal
from typing import Annotated, Sequence, TypedDict
import uuid
from langgraph.graph import END, START, StateGraph
import sys
import re
import os
import requests
from enum import Enum
import base64
from utils.image import image_file_to_base64, image_url_to_base64, image_urls_to_base64
from langgraph.graph.message import add_messages
from langgraph.graph.ui import (
    AnyUIMessage,
    ui_message_reducer,
    push_ui_message,
    UIMessage,
)
import pandas as pd
from endpoints.schemas import StreamState
from typing import Annotated
from langgraph.types import Command
from langchain_core.messages import ToolMessage
from langchain_core.tools import tool, InjectedToolCallId

import asyncio
from langchain_tavily import TavilySearch
import logging
import requests
from langchain_core.tools import tool
import json
import uuid
import os
import base64
import traceback
import time
from io import BytesIO
from fastapi import HTTPException
from pydantic import BaseModel, Field
from pydantic.fields import FieldInfo
import os
from typing import Dict, Any, Optional, List, Literal
from fastapi import HTTPException, APIRouter
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
import requests
from urllib.parse import urljoin
from utils.models import chat_model
from langgraph.types import Command
from langchain_core.messages import AIMessage
from typing import Literal
from typing import Annotated, Sequence, TypedDict
import uuid
from langgraph.graph import END, START, StateGraph
import sys
import re
import os
import requests
from enum import Enum
import base64
from utils.image import image_file_to_base64, image_url_to_base64, image_urls_to_base64
from langgraph.graph.message import add_messages
from langgraph.graph.ui import (
    AnyUIMessage,
    ui_message_reducer,
    push_ui_message,
    UIMessage,
)
import pandas as pd
from endpoints.schemas import StreamState
from typing import Annotated
from langgraph.types import Command
from langchain_core.messages import ToolMessage
from langchain_core.tools import tool, InjectedToolCallId
from langgraph.types import interrupt

OUTPUT_UI_COMPONENTS = {
    "image_output_display_ui_component": {
        "name": "image_output_display_ui_component",
        "description": "UI component to display the output images to the user",
        "props": {
            "image_urls": "List of URLs of the images to display. Example: ['https://example.com/image1.jpg', 'https://example.com/image2.jpg']",
        },
    },
    "video_output_display_ui_component": {
        "name": "video_output_display_ui_component",
        "description": "UI component to display the output videos to the user",
        "props": {
            "video_urls": "List of URLs of the videos to display. Example: ['https://example.com/video1.mp4', 'https://example.com/video2.mp4']",
        },
    },
    "canvas_output_display_ui_component": {
        "name": "canvas_output_display_ui_component",
        "description": "UI component to display the output canvases to the user",
        "props": {
            "canvas_file_urls": "List of URLs to canvas JSON files to display. Example: ['https://storage.desara.ai/ai-generated/canvas_123.json', 'https://storage.desara.ai/ai-generated/canvas_456.json']",
        },
    },
    "artboard_output_display_ui_component": {
        "name": "artboard_output_display_ui_component",
        "description": "UI component to display the output artboards to the user",
        "props": {
            "artboard_file_urls": "List of URLs to artboard JSON files to display. Example: ['https://storage.desara.ai/ai-generated/artboard_123.json', 'https://storage.desara.ai/ai-generated/artboard_456.json']",
        },
    },
}

def get_output_ui_component_names(agent_name: str) -> str:
    """Get available output UI component names from OUTPUT_UI_COMPONENTS."""
    return ", ".join(OUTPUT_UI_COMPONENTS.keys())


def get_output_prop_description(agent_name: str, component_name: str, prop_name: str) -> str:
    """Get prop description from OUTPUT_UI_COMPONENTS."""
    component = OUTPUT_UI_COMPONENTS.get(component_name, {})
    return component.get("props", {}).get(prop_name, "")


class DisplayImageItem(BaseModel):
    """An image to display with an optional description."""
    url: str = Field(description="The image URL to display")
    description: str = Field(default="", description="A short description or title for this image")


class DisplayVideoItem(BaseModel):
    """A video to display with an optional description."""
    url: str = Field(description="The video URL to display")
    description: str = Field(default="", description="A short description or title for this video")


def _normalize_media_items(items, item_class):
    """Convert a list of dicts, Pydantic models, or plain URL strings into a list of Pydantic model instances."""
    if not items:
        return []
    result = []
    for item in items:
        if isinstance(item, item_class):
            result.append(item)
        elif isinstance(item, dict):
            result.append(item_class(**item))
        elif isinstance(item, str):
            result.append(item_class(url=item))
        else:
            result.append(item_class(url=str(item)))
    return result


def helper_display_output_via_ui_component(
    tool_call_id: Annotated[str, InjectedToolCallId],
    output_image_urls: Optional[List] = None,
    output_video_urls: Optional[List] = None,
    output_canvas_file_urls: Optional[List[str]] = None,
    output_artboard_file_urls: Optional[List[str]] = None,
    message_to_user: Optional[str] = None,
    ui_component_name: Optional[str] = Field(..., description="The name of the UI component to use. One of the following: image_output_display_ui_component or video_output_display_ui_component"),
):
    image_items = _normalize_media_items(output_image_urls, DisplayImageItem)
    video_items = _normalize_media_items(output_video_urls, DisplayVideoItem)

    if image_items:
        ui_component_name = "image_output_display_ui_component"
        ui_component_props = {
            "image_urls": [item.url for item in image_items],
            "image_descriptions": [item.description for item in image_items],
        }
        output_type = "image(s)"
    elif video_items:
        ui_component_name = "video_output_display_ui_component"
        ui_component_props = {
            "video_urls": [item.url for item in video_items],
            "video_descriptions": [item.description for item in video_items],
        }
        output_type = "video(s)"
    elif output_canvas_file_urls and len(output_canvas_file_urls) > 0:
        ui_component_name = "canvas_output_display_ui_component"
        ui_component_props = {
            "canvas_file_urls": output_canvas_file_urls,
        }
        output_type = "canvas file(s)"
    elif output_artboard_file_urls and len(output_artboard_file_urls) > 0:
        ui_component_name = "artboard_output_display_ui_component"
        ui_component_props = {
            "artboard_file_urls": output_artboard_file_urls,
        }
        output_type = "artboard file(s)"
    else:
        return "No output to display, please use the appropriate UI component to display the output."

    component_id = str(uuid.uuid4())

    # interrupt({
    #     "type": "message",
    #     "role": "assistant",
    #     "content": f"{message_to_user or 'Here are your generated ' + output_type}. Review them and click Continue when ready.",
    #     "additional_kwargs": {
    #         "ui_components": {
    #             "id": component_id,
    #             "name": ui_component_name,
    #             "props": {
    #                 "resume": True,
    #                 **ui_component_props,
    #             },
    #         }
    #     }
    # })

    return Command(
        update={
            "messages": [
                ToolMessage(
                    f"{message_to_user}. The {ui_component_name} UI was displayed to the user. The output {output_type} are displayed to the user. The UI component props are: {ui_component_props}",
                    tool_call_id=tool_call_id,
                    additional_kwargs={
                        "ui_components": {
                            "id": component_id,
                            "name": ui_component_name,
                            "props": ui_component_props,
                        }
                    },
                ),
            ]
        }
    )


# --- Generic Dynamic Form (shared across all agents) ---

class FormFieldOption(BaseModel):
    """Option for select/radio/checkbox fields"""
    id: str = Field(..., description="Unique identifier for this option")
    label: str = Field(..., description="Display label for this option")
    description: Optional[str] = Field(default=None, description="Optional description/help text for this option")


class FormField(BaseModel):
    """Single form field definition for dynamic user input"""
    id: str = Field(..., description="Unique identifier for this field")
    type: Literal[
        "text",
        "textarea",
        "checkbox",
        "radio",
        "select",
        "multiselect",
        "number",
        "approval",
        "media_approval",
        "media_select",
        "todo_list",
        "file",
    ] = Field(
        ...,
        description=(
            "MUST be exactly one of these string values: "
            "'text', 'textarea', 'checkbox', 'radio', 'select', 'multiselect', "
            "'number', 'approval', 'media_approval', 'media_select', 'todo_list', 'file'. "
            "No other values (e.g. 'object', 'string', 'array', 'boolean', 'date', 'email', 'url', 'password') are accepted. "
            "For human spreadsheet editing, use the ask_user_input_spreadsheet tool instead."
        ),
    )
    label: str = Field(..., description="Display label for the field")
    description: Optional[str] = Field(default=None, description="Help text or description for the field")
    required: bool = Field(default=False, description="Whether the field is required")
    options: Optional[List[FormFieldOption]] = Field(
        default=None, description="Options for select/radio/multiselect/checkbox fields"
    )
    default_value: Optional[Any] = Field(default=None, description="Default value for the field")
    placeholder: Optional[str] = Field(default=None, description="Placeholder text for input fields")
    items: Optional[List[dict]] = Field(
        default=None, description="List of todo items with {id, content, status} for todo_list type"
    )
    accept: Optional[str] = Field(
        default=None, description="Accepted file types for file upload (e.g., 'image/*', '.pdf,.doc', 'image/jpeg,image/png')"
    )
    multiple: bool = Field(default=False, description="Whether to allow multiple file uploads")
    media_urls: Optional[List[str]] = Field(
        default=None, description="List of generated media URLs to preview for media_approval and media_select fields"
    )
    media_type: Optional[Literal["image", "video", "mixed"]] = Field(
        default=None, description="Media type for media_approval/media_select field; use mixed for mixed URLs"
    )
    min_select: Optional[int] = Field(
        default=None, description="Minimum number of media items the user must select (for media_select)"
    )
    max_select: Optional[int] = Field(
        default=None, description="Maximum number of media items the user can select (for media_select)"
    )
    approve_label: Optional[str] = Field(
        default=None, description="Custom approve button label for media_approval"
    )
    reject_label: Optional[str] = Field(
        default=None, description="Custom reject button label for media_approval"
    )
    feedback_label: Optional[str] = Field(
        default=None, description="Custom feedback field label for media_approval"
    )
    feedback_placeholder: Optional[str] = Field(
        default=None, description="Custom feedback placeholder for media_approval"
    )


class AskUserInputSchema(BaseModel):
    """Schema for the ask_user_input tool - allows agent to request structured user input"""
    title: str = Field(..., description="Title of the form/question displayed to the user")
    description: Optional[str] = Field(default=None, description="Description or context for the form")
    fields: List[FormField] = Field(..., description="List of form fields to display")
    submit_button_text: str = Field(default="Submit", description="Text for the submit button")
    cancel_button_text: Optional[str] = Field(default=None, description="Text for the cancel button (if applicable)")


@tool(args_schema=AskUserInputSchema)
def ask_user_input(
    tool_call_id: Annotated[str, InjectedToolCallId],
    runtime: Annotated[ToolRuntime, InjectedToolArg],
    title: str,
    fields: List[dict],
    description: Optional[str] = None,
    submit_button_text: str = "Submit",
    cancel_button_text: Optional[str] = None,
):
    """Ask user for structured input via a dynamic form UI. This tool displays a customizable form to collect user input.

    Use this tool when you need to:
    - Ask the user questions with multiple choice options
    - Get user approval/rejection for a plan or action
    - Collect text input from the user
    - Present a checklist or todo list for user review
    - Get multi-selection input from the user

    CRITICAL — Each field's "type" MUST be one of these exact string values (no other values are accepted):
    - "text": Single line text input
    - "textarea": Multi-line text input
    - "checkbox": Multiple checkboxes for multi-select
    - "radio": Radio buttons for single selection
    - "select": Dropdown for single selection
    - "multiselect": Multi-select dropdown
    - "number": Numeric input
    - "approval": Accept/Reject buttons for binary decisions
    - "media_approval": Media preview (image/video) with approve or
      needs-modification decision and feedback
    - "todo_list": Checklist with items that can be checked/approved
    - "file": File upload field

    For human spreadsheet editing, use the ask_user_input_spreadsheet tool instead.

    DO NOT use any other type value such as "object", "string", "array", "boolean",
    "date", "email", "url", "password", "integer", "float", or "json". These will
    cause a validation error.

    Args:
        title: Title of the form displayed to the user
        fields: List of field definitions. Each field should have:
            - id: Unique identifier for the field
            - type: MUST be one of: "text", "textarea", "checkbox", "radio",
              "select", "multiselect", "number", "approval", "media_approval",
              "todo_list", "file" — no other values allowed
            - label: Display label for the field
            - description: (optional) Help text for the field
            - required: (optional) Whether the field is required
            - options: (optional) List of {id, label, description} for
              select/radio/checkbox/multiselect
            - default_value: (optional) Default value for the field
            - placeholder: (optional) Placeholder text for text inputs
            - items: (optional) List of {id, content, status} for todo_list type
            - media_urls: (optional) List of image/video URLs for media_approval type
            - media_type: (optional) One of image/video/mixed for media_approval type
            - approve_label/reject_label/feedback_label/feedback_placeholder:
              (optional) Custom media_approval UI labels
        description: Optional description or context for the form
        submit_button_text: Text for the submit button (default: "Submit")
        cancel_button_text: Optional text for a cancel button

    Returns:
        Dictionary mapping field IDs to their values as provided by the user

    RULES:
    - Always make sure you display a free text area for the user to input their feedback or response when they dont feel the form is appropriate.
    - NEVER use a field type that is not in the supported list above. If you need structured/complex data, use "textarea" for free-form JSON input, or break it into multiple simple fields. For human spreadsheet editing, use ask_user_input_spreadsheet.
    """
    if runtime.context and getattr(runtime.context, 'autonomy', 3) >= 5:
        return {
            "status": "skipped",
            "reason": "Fully autonomous mode (autonomy=5). Skipping user input. Proceed using your best judgment based on available context.",
        }

    writer = runtime.stream_writer
    step = "Collecting user input"
    step_id = tool_call_id
    writer(json.dumps({"event": "START", "message": step, "id": step_id}))

    serializable_fields = []
    for field in fields:
        if hasattr(field, 'model_dump'):
            serializable_fields.append(field.model_dump(exclude_none=True))
        elif hasattr(field, 'dict'):
            serializable_fields.append(field.dict(exclude_none=True))
        else:
            serializable_fields.append(field)

    ui_component_name = "dynamic_form"
    ui_component_props = {
        "resume": True,
        "title": title,
        "description": description,
        "fields": serializable_fields,
        "submit_button_text": submit_button_text,
        "cancel_button_text": cancel_button_text,
    }

    user_response = interrupt({
        "type": "message",
        "role": "assistant",
        "content": f"Please provide the requested information: {title}",
        "additional_kwargs": {
            "ui_components": {
                "id": str(uuid.uuid4()),
                "name": ui_component_name,
                "props": ui_component_props,
            }
        }
    })

    writer(json.dumps({"event": "END", "message": step, "id": step_id}))
    return user_response

