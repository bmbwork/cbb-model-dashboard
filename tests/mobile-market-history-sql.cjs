// Exercise the deployed SQL against a small archive with independently reported books.
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { PGlite } = require(process.env.PGLITE_MODULE || '@electric-sql/pglite');

async function main() {
  const db = new PGlite();
  try {
    await db.exec(`
      create role anon;
      create role authenticated;
      create role service_role;
      create table cbb_slates(slate_date date, board_json jsonb);
      create table cbb_slate_revisions(slate_date date, record jsonb);
      create table cbb_game_context(slate_date date);
      create table cbb_stats_team_season(season int);
      create table college_game_history(sport text, season int, start_time timestamptz, event_id text, home_team text, away_team text);
      create table college_history_refresh_runs(sport text, season int, status text, complete boolean, completed_at timestamptz);
      create table cbb_owls_best_odds_archive(id text, archive_event_key text, provider text, provider_event_id text,
        home_team text, away_team text, commence_time_utc timestamptz, captured_at_utc timestamptz,
        snapshot_role text, capture_trigger text, market_type text, book_quotes jsonb);
      create table cbb_market_snapshots(id text, slate_date date, game_id text, provider text, provider_game_id text,
        market_type text, snapshot_time_utc timestamptz, snapshot_role text, home_line numeric, away_line numeric,
        total_line numeric, home_price numeric, away_price numeric, over_price numeric, under_price numeric, source_label text);
      create table cbb_owner_betting_splits(slate_date date, game_id text, provider text, sportsbook_scope text, market_type text, snapshot_time_utc timestamptz);
      create table cbb_consensus_splits(slate_date date, game_id text, market_type text, observed_at timestamptz, side text);
      insert into cbb_slates values ('2020-11-24','[{"Game ID":"g1","Start Time UTC":"2020-11-24T20:00:00Z","Home Team":"Home","Away Team":"Away"}]');
      insert into cbb_slate_revisions values ('2020-11-24','{"board_json":[{"Game ID":"g1","Start Time UTC":"2020-11-24T20:10:00Z","Home Team":"Home","Away Team":"Away"}]}');
      insert into cbb_market_snapshots values
        ('first','2020-11-24','g1','owls_insight_odds','ev','total','2020-11-24T18:00Z','observed',null,null,155,null,null,-110,-110,'Owls Insight · DraftKings'),
        ('middle','2020-11-24','g1','owls_insight_odds','ev','total','2020-11-24T19:00Z','observed',null,null,156,null,null,-110,-110,'Owls Insight · DraftKings'),
        ('latest','2020-11-24','g1','owls_insight_odds','ev','total','2020-11-24T19:55Z','observed',null,null,157,null,null,-110,-110,'Owls Insight · DraftKings'),
        ('invalid','2020-11-24','g1','owls_insight_odds','ev','total','2020-11-24T19:57Z','observed',null,null,158,null,null,0,-110,'Owls Insight · DraftKings');
      insert into cbb_owner_betting_splits values ('2020-11-24','g1','owls_insight','DraftKings','spread','2020-11-24T19:55Z');
    `);
    for (const [id, time, quotes, phase = 'observed', trigger = 'scheduled_hourly'] of [
      ['first', '18:00', [{ book_key: 'draftkings', away_line: 4, home_line: -4 }]],
      ['middle', '19:00', [{ book_key: 'draftkings', away_line: 5, home_line: -5 }]],
      ['new-book', '19:20', [{ book_key: 'caesars', away_line: 4.5, home_line: -4.5 }]],
      ['before-tip', '19:55', [{ book_key: 'draftkings', away_line: '6.0', home_line: '-6.0' }]],
      ['invalid', '19:57', [{ book_key: 'draftkings', away_line: null, home_line: null }]],
      ['later-revision', '20:05', [{ book_key: 'draftkings', away_line: 6.5, home_line: -6.5 }]],
      ['past-tip', '20:15', [{ book_key: 'draftkings', away_line: 7, home_line: -7 }]],
      ['final-pregame', '19:55', [{ book_key: 'draftkings', away_line: 6, home_line: -6 }], 'close', 'scheduled_close_guard'],
    ]) {
      const books = quotes.map((quote) => ({ home_price: -110, away_price: -110, ...quote }));
      await db.query(
        `insert into cbb_owls_best_odds_archive values
         ($1,'archive','owls_insight','ev','Home','Away','2020-11-24T20:25Z',$2,$3,$4,'spread',$5::jsonb)`,
        [id, '2020-11-24T' + time + 'Z', phase, trigger, JSON.stringify(books)],
      );
    }
    await db.exec(readFileSync('supabase/migrations/20261125030222_compact_cbb_mobile_market_history.sql', 'utf8'));
    const { rows: [{ board }] } = await db.query("select public.mobile_research_source_v14('2020-11-24') as board");
    const marketIds = new Set(board.markets.map((row) => row.id));
    for (const id of ['first', 'new-book', 'before-tip', 'later-revision', 'final-pregame']) assert(marketIds.has(id), id);
    for (const id of ['middle', 'past-tip']) assert(!marketIds.has(id), id);
    assert.deepEqual(board.pairedMarkets.map((row) => row.id), ['first', 'latest']);
    assert.equal(board.records.length, 2);
    assert.equal(board.splits.length, 1);
    assert.equal((await db.query('select count(*)::int as n from cbb_owls_best_odds_archive')).rows[0].n, 8);
    // On the new reader a post-tip revision cannot replace the last pregame
    // selection, its grade or its pregame splits.
    await db.exec(`
      alter table cbb_owner_betting_splits add column id serial, add column source_label text,
        add column away_line numeric, add column home_line numeric, add column total_line numeric,
        add column away_money_pct numeric, add column home_money_pct numeric,
        add column away_ticket_pct numeric, add column home_ticket_pct numeric,
        add column over_money_pct numeric, add column under_money_pct numeric,
        add column over_ticket_pct numeric, add column under_ticket_pct numeric;
      alter table cbb_slates add column published_at timestamptz;
      update cbb_slates set published_at='2020-11-24T21:00Z',
        board_json='[{"Game ID":"g1","Start Time UTC":"2020-11-24T20:00Z","Model Run At UTC":"2020-11-24T20:45Z","Model Pick":"Away"}]';
      update cbb_slate_revisions set record='{
        "published_at":"2020-11-24T14:00Z",
        "board_json":[{"Game ID":"g1","Model Run At UTC":"2020-11-24T13:55Z","Start Time UTC":"2020-11-24T20:00Z","Home Team":"Home","Away Team":"Away","Model Pick":"Home"}],
        "grading_json":[{"Game ID":"g1","Grade Eligible":true,"Status":"final","Final Home Score":70,"Final Away Score":66,"Model Winner Correct":true}]
      }';
      insert into cbb_owner_betting_splits values ('2020-11-24','g1','owls_insight','DraftKings','spread','2020-11-24T20:01Z');
      grant select on all tables in schema public to service_role;
    `);
    await db.exec(readFileSync('supabase/migrations/20261225050700_cbb_verified_board_and_market_context.sql', 'utf8'));
    await db.exec('set role service_role');
    const { rows: [{ verified }] } = await db.query("select public.mobile_research_source_v14('2020-11-24') as verified");
    await db.exec('reset role');
    assert.equal(verified.records.length, 1);
    assert.equal(verified.records[0].board_json[0]['Model Pick'], 'Home');
    assert.equal(verified.records[0].grading_json[0]['Final Home Score'], 70);
    assert.equal(verified.records[0].grading_json[0]['Model Winner Correct'], true);
    assert.deepEqual(verified.pairedMarkets.map((row) => row.id), ['first', 'latest']);
    assert.equal(verified.splits.length, 1);
    assert.equal(verified.splits[0].snapshot_time_utc, '2020-11-24T19:55:00+00:00');
    assert(!verified.markets.some(row => ['middle','later-revision','past-tip'].includes(row.id)));
    const { rows: [roles] } = await db.query(`select
      has_function_privilege('service_role','public.mobile_research_source_v14(text,text,text)','execute') as service,
      has_function_privilege('anon','public.mobile_research_source_v14(text,text,text)','execute') as anon,
      has_function_privilege('authenticated','public.mobile_research_source_v14(text,text,text)','execute') as authenticated`);
    assert.deepEqual(roles, { service: true, anon: false, authenticated: false });
    console.log('CBB mobile SQL preserves per-book endpoints, tipoff boundaries, market roles, and access');
  } finally {
    await db.close();
  }
}
main().catch((error) => { console.error(error); process.exitCode = 1; });
