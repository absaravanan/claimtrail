"""Utilities for message content handling."""

from typing import Union, List, Any

from typing import Sequence, Type, Union
import re
import uuid

from langchain_core.load import dumps
from langchain_core.messages import AIMessage, BaseMessage


def extract_text_content(content: Union[str, List[Any], None]) -> str:
    """Extract text from content, handling both string and list formats.
    
    OpenAI can return content as either:
    - A string: "hello"
    - A list of content blocks: [{"type": "text", "text": "hello"}]
    
    This function normalizes both to a string.
    
    Args:
        content: Message content that can be a string, list of content blocks, or None
        
    Returns:
        Normalized string content
    """
    if content is None:
        return ""
    if isinstance(content, BaseMessage):
        return extract_text_content(content.content)
    if isinstance(content, str):
        return content
    elif isinstance(content, list):
        text_parts = []
        for item in content:
            if isinstance(item, BaseMessage):
                text_parts.append(extract_text_content(item.content))
            if isinstance(item, dict) and item.get("type") == "text":
                text_parts.append(item.get("text", ""))
            elif isinstance(item, str):
                text_parts.append(item)
        return "".join(text_parts)
    return str(content)
