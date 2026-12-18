import cards from '../cards.module.css';
import type { components } from '@/types/api.generated';
import { forecastDirectionLabels } from '../format';
import badgeStyles from '../trend-badge.module.css';
import styles from './target-research.module.css';

type Scenario = components['schemas']['ForecastScenario'];

export function ScenarioCard({
  title,
  variant,
  scenario,
}: {
  title: string;
  variant: 'baseline' | 'improvement' | 'deterioration';
  scenario: Scenario;
}) {
  return (
    <article className={`${cards.forecastCard} ${styles.scenarioCard}`} data-variant={variant}>
      <div className="section-heading">
        <h4>{title}</h4>
        <span className={badgeStyles.badge} data-tone={scenario.direction}>
          {forecastDirectionLabels[scenario.direction]}
        </span>
      </div>
      <dl className={styles.scenarioMeta}>
        <div className={styles.scenarioMetaItem}>
          <dt>成立条件</dt>
          <dd>{scenario.condition}</dd>
        </div>
        <div className={styles.scenarioMetaItem}>
          <dt>情景判断</dt>
          <dd>{scenario.outlook}</dd>
        </div>
        <div className={styles.scenarioMetaItem}>
          <dt>失效条件</dt>
          <dd>{scenario.invalidation}</dd>
        </div>
      </dl>
      <div className={styles.evidenceBlock}>
        <p className={styles.evidenceLabel}>支持证据</p>
        <ul className="bullet-list small-text">
          {scenario.supporting_evidence.map((claim, index) => (
            <li key={index}>
              {claim.observation}
              <span className={styles.refPill}>{claim.ref}</span>
            </li>
          ))}
        </ul>
      </div>
      <div className={styles.evidenceBlock}>
        <p className={styles.evidenceLabel}>反向证据</p>
        <ul className="bullet-list small-text">
          {scenario.opposing_evidence.map((claim, index) => (
            <li key={index}>
              {claim.observation}
              <span className={styles.refPill}>{claim.ref}</span>
            </li>
          ))}
        </ul>
      </div>
    </article>
  );
}
