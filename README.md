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

Use a Stremio app with a native player for **MeTV**, **TBS** and **TNT**.
The MeTV feed carries the Sioux Falls affiliate. If TNT pauses or repeats
a scene, try another feed. Its US stream showed occasional timestamp jumps
in our December 2026 playback checks.

A channel can have no streams when no suitable source is available.

### Watching in Stremio Web

Open **ABC**, **CBS** or **NBC** and select the first stream marked **Web**.
Those three choices played in both Chrome on Windows and Firefox on Linux
in our December 2026 tests.

The **Web** label means the feed played directly in Stremio Web on Chrome.
Browser support varies. For example, **MeTV Toons** played in Chrome but
showed “Video is not supported” in Firefox. Availability also depends on
your network and the broadcaster. Some feeds carry local news or a network’s
alternate programming.

If you see “Video is not supported”, try Stremio Web with the local Stremio
streaming service disconnected. Quit the service or desktop app on your
computer, reload the browser tab and pick a **Web** stream again. The service
can try to convert live video and fail even when the browser can play it
directly. Restart the service when you need it for other streams.

For other feeds, try a Stremio app with a native player.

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
