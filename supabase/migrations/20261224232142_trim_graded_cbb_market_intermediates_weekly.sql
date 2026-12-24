create extension if not exists pg_cron;
-- Weekly overlap for corrections, delayed finals and late grading.
select cron.schedule('sf-cbb-graded-market-retention','49 9 * * 3',$sql$
with params as (select current_date-22 as lo, current_date-7 as hi),
records as (
 select s.slate_date, s.board_json as board from public.cbb_slates s, params p
 where s.slate_date between p.lo and p.hi
 union all
 select s.slate_date,s.record->'board_json' from public.cbb_slate_revisions s, params p
 where s.slate_date between p.lo and p.hi
), tips as (
 select r.slate_date, g->>'Game ID' as game_id, g->>'Home Team' as home_team, g->>'Away Team' as away_team,
  case when pg_input_is_valid(g->>'Start Time UTC','timestamp with time zone')
       then (g->>'Start Time UTC')::timestamptz end as tip
 from records r cross join lateral jsonb_array_elements(r.board) g
), stable as (
 select slate_date,game_id,min(home_team) as home_team,min(away_team) as away_team,min(tip) as tip
 from tips group by slate_date,game_id
 having count(tip)=count(*) and min(tip)=max(tip) and max(tip)<now()-interval '7 days'
    and count(home_team)=count(*) and min(home_team)=max(home_team)
    and count(away_team)=count(*) and min(away_team)=max(away_team)
), finals as materialized (
 select f.* from stable f join public.cbb_slates s using(slate_date)
 cross join lateral jsonb_array_elements(s.grading_json) g
 where s.graded_at<now()-interval '48 hours' and f.game_id=g->>'Game ID'
   and f.home_team=g->>'Home Team' and f.away_team=g->>'Away Team' and f.home_team<>f.away_team
   and g->>'Status'='Final' and g->'Grade Eligible'='true'::jsonb
   and g->>'Final Home Score' ~ '^[0-9]{1,3}([.]0+)?$' and g->>'Final Away Score' ~ '^[0-9]{1,3}([.]0+)?$'
   and case when pg_input_is_valid(g->>'Final Home Score','numeric') and pg_input_is_valid(g->>'Final Away Score','numeric')
            then (g->>'Final Home Score')::numeric<>(g->>'Final Away Score')::numeric else false end
), archive as materialized (
 select m.* from public.cbb_owls_best_odds_archive m
 where m.provider='owls_insight' and nullif(m.provider_event_id,'') is not null
   and m.snapshot_role='observed' and m.capture_trigger='scheduled_hourly'
   and m.market_type in ('spread','moneyline') and m.book_count>0
   -- Earlier than every plausible tip in the reader's +/-30 minute interval.
   and m.captured_at_utc<m.commence_time_utc-interval '30 minutes'
   and m.created_at<now()-interval '48 hours'
   and exists (select 1 from finals f where f.tip=m.commence_time_utc
     and lower(f.home_team)=lower(m.home_team) and lower(f.away_team)=lower(m.away_team))
), book_rows as (
 select a.id,a.archive_event_key,a.provider,a.provider_event_id,a.home_team,a.away_team,a.commence_time_utc,
   a.market_type,a.snapshot_role,a.capture_trigger,a.captured_at_utc,a.book_count,a.books_seen,
   coalesce(nullif(q->>'book_key',''),nullif(q->>'book',''),q->>'key') as book,
   q->'is_alternate' as alternate,q->'is_suspended' as suspended,
   case when jsonb_typeof(q->'home_price')='number' then (q->>'home_price')::numeric end hp,
   case when jsonb_typeof(q->'away_price')='number' then (q->>'away_price')::numeric end ap,
   case when jsonb_typeof(q->'home_line')='number' then (q->>'home_line')::numeric end hl,
   case when jsonb_typeof(q->'away_line')='number' then (q->>'away_line')::numeric end al
 from archive a cross join lateral (
   select value as q from jsonb_array_elements(case when jsonb_typeof(a.book_quotes)='array' then a.book_quotes else '[]'::jsonb end)
   union all
   select value||jsonb_build_object('book',key) from jsonb_each(case when jsonb_typeof(a.book_quotes)='object' then a.book_quotes else '{}'::jsonb end)
 ) b
), endpoints as (
 select b.*,min(captured_at_utc) over series as first_at,max(captured_at_utc) over series as last_at,
   count(*) over (partition by id) as n
 from book_rows b
 window series as (partition by archive_event_key,provider,provider_event_id,home_team,away_team,commence_time_utc,
   market_type,book,snapshot_role,capture_trigger,alternate,suspended,
   (abs(hp)>=100 and (market_type='moneyline' or hl is not null)),
   (abs(ap)>=100 and (market_type='moneyline' or al is not null)),
   (market_type='moneyline' or abs(hl+al)<=.01),
   (case when alternate='true'::jsonb then hl end),(case when alternate='true'::jsonb then al end))
), removable_archive as materialized (
 select id from endpoints group by id
 having count(distinct book)=max(n)
    and bool_and((n=book_count and nullif(btrim(book),'') is not null and books_seen ? book
      and case when jsonb_typeof(books_seen)='array' then jsonb_array_length(books_seen)=n else false end
      and coalesce(alternate,'false'::jsonb)='false'::jsonb and coalesce(suspended,'false'::jsonb)='false'::jsonb
      and abs(hp)>=100 and abs(ap)>=100 and (market_type='moneyline' or abs(hl+al)<=.01)
      and captured_at_utc>first_at and captured_at_utc<last_at) is true)
), paired as (
 select m.id,m.snapshot_time_utc,min(m.snapshot_time_utc) over series as first_at,
        max(m.snapshot_time_utc) over series as last_at
 from public.cbb_market_snapshots m join finals f using(slate_date,game_id)
 where m.snapshot_role='observed' and m.provider='owls_insight_odds' and nullif(m.provider_game_id,'') is not null
   and m.source_label~'^Owls Insight · [^·]+$' and m.snapshot_time_utc<f.tip
   and m.created_at<now()-interval '48 hours' and m.updated_at<now()-interval '48 hours'
   and nullif(to_jsonb(m)->>'capture_trigger','') is null
   and m.opening_home_line is null and m.opening_away_line is null and m.opening_total is null
   and case when m.market_type='total' then m.total_line>0 and abs(m.over_price)>=100 and abs(m.under_price)>=100
            when m.market_type='spread' then abs(m.home_line+m.away_line)<=.01 and abs(m.home_price)>=100 and abs(m.away_price)>=100
            when m.market_type='moneyline' then abs(m.home_price)>=100 and abs(m.away_price)>=100 else false end
 window series as (partition by m.slate_date,m.game_id,m.provider,m.provider_game_id,m.source_label,m.market_type,
                   m.snapshot_role,f.tip)
), removable_paired as materialized (
 select distinct id from paired where first_at<snapshot_time_utc and snapshot_time_utc<last_at
)

, del_archive as (delete from public.cbb_owls_best_odds_archive a using removable_archive r
 where a.id=r.id and a.snapshot_role='observed' returning a.id),
 del_paired as (delete from public.cbb_market_snapshots m using removable_paired r
 where m.id=r.id and m.snapshot_role='observed' returning m.id)

select (select count(*) from del_archive) deleted_a, (select count(*) from del_paired) deleted_p,(select count(*) from finals) as final_games, (select count(*) from removable_archive) as archive_candidates,
       (select count(*) from removable_paired) as paired_candidates;

$sql$);
