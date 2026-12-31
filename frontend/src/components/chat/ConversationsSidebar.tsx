import { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { motion, AnimatePresence } from 'framer-motion';
import { createPortal } from 'react-dom';
import {
  MoreVertical,
  Pencil,
  Trash2,
  Loader2,
  Plus,
  LogOut,
  Settings2,
  Play,
  Bot,
  Wrench,
  Zap,
  Brain,
  FileText,
  PanelLeftClose,
} from 'lucide-react';
import { useChatStore, type Conversation } from '../../stores/chatStore';
import { useAuthStore } from '../../stores/authStore';
import { loadChats, renameChatTitle, deleteChat } from '../../api/chat';
import { logoutUser } from '../../api/auth';
import { APP_NAME } from '../../config/appConfig';
import { getInitials } from '../../utils/extra';
import claimtrailIcon from '../../assets/claimtrail-icon.svg';

function getDateLabel(dateStr?: string): string {
  if (!dateStr) return 'Older';
  const date = new Date(dateStr);
  if (isNaN(date.getTime())) return 'Older';
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const target = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const diffDays = Math.floor((today.getTime() - target.getTime()) / 86400000);
  if (diffDays === 0) return 'TODAY';
  if (diffDays === 1) return 'YESTERDAY';
  return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }).toUpperCase();
}

function formatDateTime(dateStr?: string): string {
  if (!dateStr) return 'Unavailable';
  const date = new Date(dateStr);
  if (Number.isNaN(date.getTime())) return dateStr;
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date);
}

export function ConversationsSidebar({ onClose }: { onClose?: () => void }) {
  const navigate = useNavigate();
  const { chatId: activeChatId } = useParams();
  const { workspaceId } = useAuthStore();
  const userName = useAuthStore((s) => s.userName);
  const email = useAuthStore((s) => s.email);
  const avatarUrl = useAuthStore((s) => s.avatarUrl);
  const { conversations, setConversations, conversationsStatus } = useChatStore();
  const sidebarRevealChatId = useChatStore((s) => s.sidebarRevealChatId);
  const setSidebarRevealChatId = useChatStore((s) => s.setSidebarRevealChatId);
  const openAgentSettings = useChatStore((s) => s.openAgentSettings);
  const agentSettingsSection = useChatStore((s) => s.agentSettingsSection);
  const agentSettingsOpen = useChatStore((s) => s.agentSettingsOpen);
  const [revealRowEl, setRevealRowEl] = useState<HTMLDivElement | null>(null);

  const [menuOpenFor, setMenuOpenFor] = useState<string | null>(null);
  const [menuPosition, setMenuPosition] = useState<{ top: number; left: number } | null>(null);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [profileMenuOpen, setProfileMenuOpen] = useState(false);
  const [isLoggingOut, setIsLoggingOut] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const menuTriggerRef = useRef<HTMLButtonElement | null>(null);
  const profileMenuRef = useRef<HTMLDivElement>(null);
  const profileTriggerRef = useRef<HTMLButtonElement>(null);

  const fetchConversations = useCallback(async () => {
    if (!workspaceId) return;
    setIsLoading(true);
    setLoadError(false);
    try {
      const chats = await loadChats(workspaceId);
      setConversations(
        chats.map((c: Record<string, unknown>) => ({
          id: c.conversation_id || c.id || c._id,
          title: c.title || 'New chat',
          created_at: c.created_at as string,
          updated_at: c.updated_at as string,
          meta: c.meta as Record<string, unknown>,
        })) as Conversation[],
      );
    } catch {
      setLoadError(true);
    } finally {
      setIsLoading(false);
    }
  }, [workspaceId, setConversations]);

  useEffect(() => {
    fetchConversations();
  }, [fetchConversations]);

  useEffect(() => {
    if (!menuOpenFor) return;

    const updateMenuPosition = () => {
      const triggerRect = menuTriggerRef.current?.getBoundingClientRect();
      if (!triggerRect) {
        setMenuPosition(null);
        return;
      }
      setMenuPosition({
        top: triggerRect.bottom + 8,
        left: Math.max(8, triggerRect.left - 220 + triggerRect.width),
      });
    };

    updateMenuPosition();

    const handleClick = (e: MouseEvent) => {
      const target = e.target as Node;
      if (menuRef.current?.contains(target) || menuTriggerRef.current?.contains(target)) {
        return;
      }
      setMenuOpenFor(null);
    };

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setMenuOpenFor(null);
      }
    };

    const handleScrollOrResize = () => {
      updateMenuPosition();
    };

    document.addEventListener('mousedown', handleClick);
    document.addEventListener('keydown', handleKeyDown);
    window.addEventListener('resize', handleScrollOrResize);
    window.addEventListener('scroll', handleScrollOrResize, true);
    return () => {
      document.removeEventListener('mousedown', handleClick);
      document.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('resize', handleScrollOrResize);
      window.removeEventListener('scroll', handleScrollOrResize, true);
    };
  }, [menuOpenFor]);

  const handleNewChat = () => {
    if (sidebarRevealChatId) setSidebarRevealChatId(null);
    navigate('/');
  };

  const handleSelectChat = (id: string) => {
    if (sidebarRevealChatId && sidebarRevealChatId !== id) {
      setSidebarRevealChatId(null);
    }
    navigate(`/chat/${id}`);
  };

  const handleRename = async (id: string) => {
    if (!workspaceId || !renameValue.trim()) return;
    await renameChatTitle(workspaceId, id, renameValue.trim());
    setRenamingId(null);
    fetchConversations();
  };

  const handleDelete = async (id: string) => {
    if (!workspaceId) return;
    await deleteChat(workspaceId, id);
    setMenuOpenFor(null);
    if (activeChatId === id) navigate('/');
    fetchConversations();
  };

  const handleLogout = async () => {
    if (isLoggingOut) return;
    setIsLoggingOut(true);
    try {
      await logoutUser();
    } catch {
      useAuthStore.getState().clearAuth();
    } finally {
      setProfileMenuOpen(false);
      setIsLoggingOut(false);
    }
  };

  useEffect(() => {
    if (!profileMenuOpen) return;
    const handleClick = (e: MouseEvent) => {
      const target = e.target as Node;
      if (profileMenuRef.current?.contains(target) || profileTriggerRef.current?.contains(target)) {
        return;
      }
      setProfileMenuOpen(false);
    };
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setProfileMenuOpen(false);
    };
    document.addEventListener('mousedown', handleClick);
    document.addEventListener('keydown', handleKey);
    return () => {
      document.removeEventListener('mousedown', handleClick);
      document.removeEventListener('keydown', handleKey);
    };
  }, [profileMenuOpen]);

  const groupedByDate = useMemo(() => {
    const groups: { label: string; convs: Conversation[] }[] = [];
    const labelMap = new Map<string, Conversation[]>();
    const labelOrder: string[] = [];
    for (const conv of conversations) {
      const label = getDateLabel(conv.updated_at || conv.created_at);
      if (!labelMap.has(label)) {
        labelMap.set(label, []);
        labelOrder.push(label);
      }
      labelMap.get(label)!.push(conv);
    }
    for (const label of labelOrder) {
      groups.push({ label, convs: labelMap.get(label)! });
    }
    return groups;
  }, [conversations]);

  useEffect(() => {
    if (!sidebarRevealChatId || !revealRowEl) return;
    revealRowEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [sidebarRevealChatId, revealRowEl]);

  useEffect(() => {
    if (!sidebarRevealChatId) return;
    const timer = window.setTimeout(() => {
      setSidebarRevealChatId(null);
    }, 900);
    return () => window.clearTimeout(timer);
  }, [sidebarRevealChatId, setSidebarRevealChatId]);

  const profileDisplayName = userName || email || 'Account';
  const profileSubtitle = userName && email ? email : null;

  const settingsNavItems: { id: string; label: string; icon: typeof Settings2 }[] = [
    { id: 'agents', label: 'Agents', icon: Bot },
    { id: 'tools', label: 'Tools', icon: Wrench },
    { id: 'skills', label: 'Skills', icon: Zap },
    { id: 'evals', label: 'Evals', icon: Play },
    { id: 'memory', label: 'Memory', icon: Brain },
  ];

  return (
    <div className="box-border content-stretch flex flex-col h-full items-start relative shrink-0 w-[272px] font-['Inter',sans-serif] border-r border-[var(--alias-border-subtle)] bg-[var(--alias-surface-canvas)]">
      {/* Header */}
      <div className="content-stretch flex items-center justify-between relative shrink-0 w-full px-[16px] pt-[16px] pb-[20px]">
        <div className="flex items-center gap-[10px] min-w-0">
          <span
            aria-hidden="true"
            className="inline-block size-[28px] shrink-0 bg-[var(--alias-text---icons-primary)]"
            style={{
              maskImage: `url("${claimtrailIcon}")`,
              WebkitMaskImage: `url("${claimtrailIcon}")`,
              maskSize: 'contain',
              WebkitMaskSize: 'contain',
              maskRepeat: 'no-repeat',
              WebkitMaskRepeat: 'no-repeat',
              maskPosition: 'center',
              WebkitMaskPosition: 'center',
            }}
          />
          <span className="font-['Inter',sans-serif] font-semibold text-[var(--alias-text---icons-primary)] text-[20px] leading-[24px] tracking-[-0.03em] lowercase truncate">
            {APP_NAME}
          </span>
        </div>
        {onClose && (
          <button
            onClick={onClose}
            className="flex items-center justify-center size-[28px] rounded-[8px] text-[var(--alias-text---icons-tertiary)] cursor-pointer hover:bg-[var(--alias-surface-subtle)] hover:text-[var(--alias-text---icons-primary)] transition-colors shrink-0"
            aria-label="Collapse sidebar"
            title="Collapse sidebar"
          >
            <PanelLeftClose className="size-[16px]" />
          </button>
        )}
      </div>

      <div className="flex flex-col gap-[2px] px-[12px] w-full shrink-0">
        {/* New chat action row */}
        <button
          onClick={handleNewChat}
          className="flex items-center gap-[10px] w-full px-[8px] h-[32px] rounded-[8px] text-[var(--alias-text---icons-primary)] text-[13px] font-['Inter',sans-serif] font-medium cursor-pointer hover:bg-[var(--alias-surface-subtle)] transition-colors shrink-0"
        >
          <Plus className="size-[16px] text-[var(--alias-text---icons-secondary)]" />
          <span>New chat</span>
        </button>

        <button
          onClick={() => navigate('/patents')}
          className="flex items-center gap-[10px] w-full px-[8px] h-[32px] rounded-[8px] text-[var(--alias-text---icons-primary)] text-[13px] font-medium hover:bg-[var(--alias-surface-subtle)] transition-colors"
        >
          <FileText className="size-[16px] text-[var(--alias-text---icons-secondary)]" />
          <span>Patent research</span>
        </button>


      </div>

      {/* Settings section */}
      <div className="flex flex-col w-full shrink-0 mt-[6px] px-[12px]">
        <div className="flex flex-col gap-[2px]">
          {settingsNavItems.map((item) => {
            const Icon = item.icon;
            const isActive = agentSettingsOpen && agentSettingsSection === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => openAgentSettings(item.id)}
                className={`flex items-center gap-[10px] w-full px-[8px] h-[30px] rounded-[8px] text-[13px] font-['Inter',sans-serif] cursor-pointer transition-colors shrink-0 ${
                  isActive
                    ? 'bg-[var(--alias-surface-subtle)] text-[var(--alias-text---icons-primary)] font-medium'
                    : 'text-[var(--alias-text---icons-secondary)] font-normal hover:bg-[var(--alias-surface-subtle)] hover:text-[var(--alias-text---icons-primary)]'
                }`}
              >
                <Icon className="size-[15px] text-[var(--alias-text---icons-secondary)] shrink-0" />
                <span className="truncate">{item.label}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Conversation list grouped by date */}
      <div className="flex flex-col items-start relative w-full flex-1 min-h-0 overflow-y-auto themed-scrollbar mt-3 px-[12px] pb-[8px]">
        <div className="font-['Inter',sans-serif] font-medium text-[10px] text-[var(--alias-text---icons-muted)] tracking-[0.08em] uppercase px-[8px] pb-[4px]">
          Recents
        </div>
        {isLoading && conversations.length === 0 && (
          <div className="flex items-center justify-center py-8 w-full">
            <Loader2 className="size-5 text-[var(--alias-text---icons-tertiary)] animate-spin" />
          </div>
        )}
        {loadError && conversations.length === 0 && (
          <div className="flex flex-col items-center gap-2 py-8 w-full">
            <p className="text-[12px] text-[var(--alias-text---icons-errorcont)]">Failed to load chats</p>
            <button
              onClick={fetchConversations}
              className="text-[12px] text-[var(--alias-border-focus)] hover:underline"
            >
              Retry
            </button>
          </div>
        )}
        <AnimatePresence>
          {groupedByDate.map((group) => (
            <div key={group.label} className="w-full mb-2">
              {group.label !== 'TODAY' && (
                <div className="font-['Inter',sans-serif] font-medium text-[10px] text-[var(--alias-text---icons-muted)] tracking-[0.08em] uppercase px-[8px] pt-[10px] pb-[4px]">
                  {group.label}
                </div>
              )}
              {group.convs.map((conv) => {
                const isRevealed = conv.id === sidebarRevealChatId;
                return (
                <motion.div
                  key={conv.id}
                  ref={isRevealed ? setRevealRowEl : undefined}
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  className={`group relative flex items-center gap-[8px] px-[8px] h-[32px] rounded-[8px] cursor-pointer transition-colors duration-200 w-full ${
                    isRevealed
                      ? 'ring-1 ring-[var(--alias-text---icons-primary)]/15 bg-[var(--alias-surface-subtle)]'
                      : activeChatId === conv.id
                        ? 'bg-[var(--alias-surface-subtle)]'
                        : 'hover:bg-[var(--alias-surface-subtle)]'
                  }`}
                  onClick={() => handleSelectChat(conv.id)}
                >
                  {conversationsStatus[conv.id]?.hasUnreadResponse && activeChatId !== conv.id && !conversationsStatus[conv.id]?.isProcessing && (
                    <span className="size-[6px] rounded-full bg-[var(--alias-fill-info-solid)] shrink-0" />
                  )}
                  {renamingId === conv.id ? (
                    <input
                      autoFocus
                      value={renameValue}
                      onChange={(e) => setRenameValue(e.target.value)}
                      onBlur={() => handleRename(conv.id)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') handleRename(conv.id);
                        if (e.key === 'Escape') setRenamingId(null);
                      }}
                      onClick={(e) => e.stopPropagation()}
                      className="flex-1 text-[13px] font-['Inter',sans-serif] bg-[var(--alias-surface-base)] border border-[var(--alias-border-default)] rounded-[6px] px-[6px] py-[2px] outline-none min-w-0 focus-visible:ring-1 focus-visible:ring-[var(--alias-text---icons-primary)]/20"
                    />
                  ) : (
                    <p className={`font-['Inter',sans-serif] grow leading-[18px] min-w-0 overflow-hidden text-ellipsis text-nowrap text-[13px] ${activeChatId === conv.id ? 'font-medium text-[var(--alias-text---icons-primary)]' : 'font-normal text-[var(--alias-text---icons-secondary)]'}`}>
                      {conv.title}
                    </p>
                  )}
                  {conversationsStatus[conv.id]?.isProcessing && (
                    <Loader2 className="size-3.5 text-[var(--alias-text---icons-tertiary)] animate-spin shrink-0" />
                  )}
                  <div className="relative shrink-0">
                    <button
                      ref={menuOpenFor === conv.id ? menuTriggerRef : undefined}
                      className="opacity-0 group-hover:opacity-100 transition-opacity size-[22px] flex items-center justify-center rounded-[6px] hover:bg-[var(--alias-surface-raised)]"
                      onClick={(e) => {
                        e.stopPropagation();
                        if (menuOpenFor === conv.id) {
                          setMenuOpenFor(null);
                          return;
                        }
                        menuTriggerRef.current = e.currentTarget;
                        setMenuOpenFor(conv.id);
                      }}
                    >
                      <MoreVertical className="size-[14px] text-[var(--alias-text---icons-tertiary)]" />
                    </button>
                  </div>
                </motion.div>
                );
              })}
            </div>
          ))}
        </AnimatePresence>
        {conversations.length === 0 && !isLoading && !loadError && (
          <p className="font-['Inter',sans-serif] font-normal text-[14px] text-[var(--alias-text---icons-tertiary)] text-center py-8 w-full opacity-50">
            No chats yet
          </p>
        )}
      </div>

      {/* User profile footer */}
      <div className="shrink-0 w-full border-t border-[var(--alias-border-subtle)] p-[8px] relative">
        <button
          ref={profileTriggerRef}
          type="button"
          onClick={() => setProfileMenuOpen((open) => !open)}
          className={`group relative flex items-center gap-[10px] w-full px-[8px] py-[8px] rounded-[10px] cursor-pointer transition-colors ${
            profileMenuOpen
              ? 'bg-[var(--alias-surface-subtle)]'
              : 'hover:bg-[var(--alias-surface-subtle)]'
          }`}
          aria-haspopup="menu"
          aria-expanded={profileMenuOpen}
        >
          <div className="relative shrink-0">
            {avatarUrl ? (
              <img
                src={avatarUrl}
                alt={profileDisplayName}
                className="size-[28px] rounded-full object-cover"
              />
            ) : (
              <div className="size-[28px] rounded-full bg-[var(--alias-surface-raised)] flex items-center justify-center text-[11px] font-semibold text-[var(--alias-text---icons-secondary)]">
                {getInitials(userName || email || undefined)}
              </div>
            )}
            <div aria-hidden="true" className="absolute border border-[var(--alias-border-subtle)] inset-0 rounded-full pointer-events-none" />
          </div>
          <div className="flex flex-col min-w-0 flex-1 items-start">
            <span className="font-medium text-[13px] leading-[18px] text-[var(--alias-text---icons-primary)] truncate max-w-full">
              {profileDisplayName}
            </span>
            {profileSubtitle && (
              <span className="text-[11px] leading-[14px] text-[var(--alias-text---icons-tertiary)] truncate max-w-full">
                {profileSubtitle}
              </span>
            )}
          </div>
          <MoreVertical className="size-[14px] text-[var(--alias-text---icons-tertiary)] shrink-0" />
        </button>
        {profileMenuOpen && (
          <div
            ref={profileMenuRef}
            role="menu"
            className="absolute bottom-[calc(100%+4px)] left-[8px] right-[8px] z-30 rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] py-[4px] shadow-[0_8px_24px_-4px_rgba(0,0,0,0.12),0_2px_6px_-2px_rgba(0,0,0,0.06)]"
          >
            {(userName || email) && (
              <>
                <div className="px-[12px] py-[8px]">
                  {userName && (
                    <div className="text-[13px] font-medium text-[var(--alias-text---icons-primary)] truncate">
                      {userName}
                    </div>
                  )}
                  {email && (
                    <div className="text-[11px] text-[var(--alias-text---icons-tertiary)] truncate">
                      {email}
                    </div>
                  )}
                </div>
                <div className="mx-[8px] h-px bg-[var(--alias-border-subtle)]" />
              </>
            )}
            <button
              type="button"
              onClick={() => {
                setProfileMenuOpen(false);
                openAgentSettings('general');
              }}
              className="flex items-center gap-[8px] px-[12px] py-[8px] text-[13px] text-[var(--alias-text---icons-primary)] hover:bg-[var(--alias-surface-subtle)] w-full text-left font-['Inter',sans-serif] transition-colors"
            >
              <Settings2 className="size-[14px]" />
              Settings
            </button>
            <div className="mx-[8px] h-px bg-[var(--alias-border-subtle)]" />
            <button
              type="button"
              onClick={() => void handleLogout()}
              disabled={isLoggingOut}
              className="flex items-center gap-[8px] px-[12px] py-[8px] text-[13px] text-[var(--alias-text---icons-primary)] hover:bg-[var(--alias-surface-subtle)] w-full text-left font-['Inter',sans-serif] transition-colors disabled:opacity-60 disabled:cursor-not-allowed"
            >
              {isLoggingOut ? (
                <Loader2 className="size-[14px] animate-spin" />
              ) : (
                <LogOut className="size-[14px]" />
              )}
              {isLoggingOut ? 'Signing out…' : 'Sign out'}
            </button>
          </div>
        )}
      </div>

      {menuOpenFor && menuPosition && (() => {
        const openConversation = conversations.find((conversation) => conversation.id === menuOpenFor);
        if (!openConversation) return null;
        return createPortal(
          <div
            ref={menuRef}
            style={{
              position: 'fixed',
              top: menuPosition.top,
              left: menuPosition.left,
            }}
            className="z-[100] min-w-[220px] rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] py-[4px] shadow-[0_8px_24px_-4px_rgba(0,0,0,0.12),0_2px_6px_-2px_rgba(0,0,0,0.06)]"
          >
            <div className="px-[12px] py-[10px]">
              <div className="grid gap-[8px]">
                <div>
                  <div className="text-[11px] uppercase tracking-[0.04em] text-[var(--alias-text---icons-tertiary)]">
                    Created at
                  </div>
                  <div className="mt-[2px] text-[13px] text-[var(--alias-text---icons-primary)]">
                    {formatDateTime(openConversation.created_at)}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] uppercase tracking-[0.04em] text-[var(--alias-text---icons-tertiary)]">
                    Updated at
                  </div>
                  <div className="mt-[2px] text-[13px] text-[var(--alias-text---icons-primary)]">
                    {formatDateTime(openConversation.updated_at ?? openConversation.created_at)}
                  </div>
                </div>
              </div>
            </div>
            <div className="mx-[8px] h-px bg-[var(--alias-border-subtle)]" />
            <button
              className="flex items-center gap-[8px] px-[12px] py-[8px] text-[14px] text-[var(--alias-text---icons-primary)] hover:bg-[var(--alias-surface-subtle)] w-full text-left font-['Inter',sans-serif] transition-colors"
              onClick={() => {
                setRenamingId(openConversation.id);
                setRenameValue(openConversation.title);
                setMenuOpenFor(null);
              }}
            >
              <Pencil className="size-[14px]" />
              Rename
            </button>
            <button
              className="flex items-center gap-[8px] px-[12px] py-[8px] text-[14px] text-[var(--alias-text---icons-errorcont)] hover:bg-[var(--alias-surface-error)] w-full text-left font-['Inter',sans-serif] transition-colors"
              onClick={() => {
                void handleDelete(openConversation.id);
              }}
            >
              <Trash2 className="size-[14px]" />
              Delete
            </button>
          </div>,
          document.body,
        );
      })()}
    </div>
  );
}
