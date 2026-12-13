# USA TV Next

169 TV channels across 10 genres: Sports, Entertainment, News, Premium, Kids, Lifestyle, Documentaries, Local, Music, Latino.

Static Stremio addon hosted entirely on GitHub using raw URLs — no server required.

## Install

```
stremio://raw.githubusercontent.com/yowmamasita/usa-tv-next/main/manifest.json
```

[Install via Stremio Web](https://web.stremio.com/#/addons?addon=https%3A%2F%2Fraw.githubusercontent.com%2Fyowmamasita%2Fusa-tv-next%2Fmain%2Fmanifest.json)

## Choosing a stream

Feeds identified as US sources appear first. **Unverified** means the available
information could not confirm the region. Programs or ads can be in another
language, and local affiliates can run different schedules. The Latino category
includes Spanish-language channels.

A channel can have no streams when no suitable source is available. If your
browser reports “Video not supported”, try a Stremio app with a native player.
The addon marks its streams as `notWebReady`.

## Routes

| Stremio Resource | URL Path |
|---|---|
| Manifest | `/manifest.json` |
| Catalog | `/catalog/tv/all.json` |
| Catalog (genre) | `/catalog/tv/all/genre={Genre}.json` |
| Meta | `/meta/tv/{id}.json` |
| Stream | `/stream/tv/{id}.json` |

## Structure

```
manifest.json
catalog/tv/all.json
catalog/tv/all/genre={Genre}.json
meta/tv/ustv-{uuid}.json
stream/tv/ustv-{uuid}.json
public/logo.png
public/background.jpg
public/logos/usa/{channel}.png
public/posters/usa/{channel}.png
```

## Channel artwork

The [Comedy Central logo](https://github.com/tv-logo/tv-logos/blob/main/countries/united-states/comedy-central-us.png) comes from TV Logos.
