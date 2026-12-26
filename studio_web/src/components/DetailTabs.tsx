export interface DetailTabItem {
  id: string;
  label: string;
  count?: number;
}

interface DetailTabsProps {
  tabs: DetailTabItem[];
  active: string;
  onChange: (id: string) => void;
  ariaLabel: string;
}

export function DetailTabs({
  tabs,
  active,
  onChange,
  ariaLabel,
}: DetailTabsProps) {
  return (
    <div className="wf-tabs" role="tablist" aria-label={ariaLabel}>
      {tabs.map((tab) => {
        const isActive = tab.id === active;
        return (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={isActive}
            className={`wf-tab-btn${isActive ? ' is-active' : ''}`}
            onClick={() => onChange(tab.id)}
          >
            <span>{tab.label}</span>
            {tab.count !== undefined ? (
              <span className="wf-tab-count tabular">{tab.count}</span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
