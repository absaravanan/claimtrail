import type {
  ComponentRegistryEntry,
} from 'chat-component-types';

class ComponentRegistry {
  private entries = new Map<string, ComponentRegistryEntry>();

  register(entry: ComponentRegistryEntry): void {
    this.entries.set(entry.name, entry);
    entry.aliases?.forEach((alias) => this.entries.set(alias, entry));
  }

  lookup(name: string): ComponentRegistryEntry | undefined {
    return this.entries.get(name);
  }

  listAll(): ComponentRegistryEntry[] {
    const seen = new Set<string>();
    const result: ComponentRegistryEntry[] = [];
    for (const entry of this.entries.values()) {
      if (!seen.has(entry.name)) {
        seen.add(entry.name);
        result.push(entry);
      }
    }
    return result;
  }
}

export const registry = new ComponentRegistry();
