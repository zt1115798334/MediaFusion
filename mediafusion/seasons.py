from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from mediafusion.enrichment import _client_and_cache
from mediafusion.models import Episode, Media, Season


async def refresh_season_episodes(session: Session, media: Media, season_number: int) -> int:
    if media.media_type != "tv" or not media.tmdb_id:
        raise ValueError("This media item has no matched TMDB TV record")
    if season_number < 0:
        raise ValueError("Season number must be zero or greater")

    client, cache = _client_and_cache()
    details = await client.season_details(media.tmdb_id, season_number)
    season = session.scalar(select(Season).where(
        Season.media_id == media.id,
        Season.season_number == season_number,
    ))
    if season is None:
        season = Season(media_id=media.id, season_number=season_number, name=details.name)
        session.add(season)
        session.flush()

    season.tmdb_id = details.tmdb_id or None
    season.name = details.name
    season.overview = details.overview
    season.air_date = details.air_date
    season.vote_average = details.vote_average
    poster = await cache.cache_tmdb_image(details.poster_path, "w300")
    if poster:
        season.poster_path = poster

    # Only prune stale rows when the upstream supplied a non-empty authoritative list.
    episode_numbers = [item.episode_number for item in details.episodes]
    if episode_numbers:
        session.execute(delete(Episode).where(
            Episode.season_id == season.id,
            Episode.episode_number.not_in(episode_numbers),
        ))

    for item in details.episodes:
        episode = session.scalar(select(Episode).where(
            Episode.season_id == season.id,
            Episode.episode_number == item.episode_number,
        ))
        if episode is None:
            episode = Episode(
                season_id=season.id,
                episode_number=item.episode_number,
                name=item.name,
            )
            session.add(episode)
        episode.tmdb_id = item.tmdb_id or None
        episode.name = item.name
        episode.overview = item.overview
        episode.air_date = item.air_date
        episode.runtime = item.runtime
        episode.vote_average = item.vote_average
        still = await cache.cache_tmdb_image(item.still_path, "w300")
        if still:
            episode.still_path = still

    season.episode_count = len(details.episodes)
    session.commit()
    return len(details.episodes)
