// The address of a dashboard within a portal: one made for portals, if the portal has one of that name, else one of the site.
import '../words';

import { Suspense } from 'react';
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router';

import { Attribution, CreditsBelow } from '../../components/Attribution';
import { Failed, Loading } from '../../components/states';
import { TabName } from '../../components/TabName';
import { formatTime } from '../../format';
import { DashboardPage } from '../../pages/DashboardPage';
import { alone, OrgContext, useOrg, type Org } from '../context';
import { Head } from '../Head';
import org from '../org.module.css';
import { boardsOf } from '.';
import type { Board } from './board';
import css from './boards.module.css';

export function BoardPage() {
  const { slug = '' } = useParams();
  const org = useOrg();
  const board = boardsOf(org.boards).find((b) => b.name === slug);
  if (!board) return <DashboardPage />;
  return (
    // the sentence is about the municipality, as on the card, also when the page has the neighbours
    <OrgContext value={alone(org)}>
      <Made key={board.name} board={board} near={org} />
    </OrgContext>
  );
}

function Made({ board: { label, useNow, Page }, near }: { board: Board; near: Org }) {
  const { t, i18n } = useTranslation();
  const now = useNow();
  // the sentence at the top and the parts of the page often have the same sources: all are named once, at its end
  return (
    <CreditsBelow>
      <TabName name={t(label)} />
      <Head title={t(label)} reach />
      {now.state === 'loading' && <Loading />}
      {now.state === 'failed' && <Failed />}
      {now.state === 'none' && <p className={org.lead}>{t('orgBoards.nothing')}</p>}
      {now.state === 'ok' && (
        <div className={css.now} data-tone={now.tone}>
          <p>{now.text}</p>
          {now.at && <small>{t('orgBoards.at', { time: formatTime(now.at, i18n.language) })}</small>}
          <Attribution credits={now.credits} />
        </div>
      )}
      {(now.state === 'ok' || now.state === 'failed') && (
        <OrgContext value={near}>
          <Suspense fallback={<Loading />}>
            <Page />
          </Suspense>
        </OrgContext>
      )}
    </CreditsBelow>
  );
}
