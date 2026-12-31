import { Tabs } from "radix-ui";
import type { ComponentType } from "react";
import { useSearchParams } from "react-router";

export interface TabDef {
  id: string;
  label: string;
  body: ComponentType;
}

/** Tabs whose choice lives in the address, so a tab can be linked to and survives a reload. */
export function PageTabs({ tabs, label }: { tabs: readonly TabDef[]; label: string }) {
  const [params, setParams] = useSearchParams();
  const tab = tabs.find((t) => t.id === params.get("tab"))?.id ?? tabs[0].id;
  return (
    <Tabs.Root value={tab} onValueChange={(v) => setParams({ tab: v }, { replace: true })}>
      <Tabs.List aria-label={label} className="mb-6 flex gap-1 overflow-x-auto border-b border-line">
        {tabs.map((t) => (
          <Tabs.Trigger
            key={t.id}
            value={t.id}
            className="-mb-px border-b-2 border-transparent px-3 py-2 -outline-offset-2 text-[15px] whitespace-nowrap text-muted transition-colors hover:text-ink data-[state=active]:border-flow data-[state=active]:font-medium data-[state=active]:text-ink"
          >
            {t.label}
          </Tabs.Trigger>
        ))}
      </Tabs.List>
      {tabs.map(({ id, body: Body }) => (
        <Tabs.Content key={id} value={id} className="focus-visible:outline-none">
          {tab === id && <Body />}
        </Tabs.Content>
      ))}
    </Tabs.Root>
  );
}
