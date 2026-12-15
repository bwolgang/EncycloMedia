"""Starter genre trees for the Genres page, one per media type.

TOP lists the overarching genres a new catalog starts with: (name, description, aliases).
Aliases are other names for the same family; they're only used to file your genres
(a genre called "RPG" or "Action RPG" goes under Role-Playing), never shown.

SUB lists well-known subgenres: (name, parents, description). Nothing here appears on
the Genres page until one of your items uses that genre; then it's filed under the
listed parents (or, if a parent isn't in your tree, under that parent's own parents),
with this description. Everything is editable afterwards on the Genres page.

All descriptions are written for EncycloMedia.
"""

TOP = {
    "music": [
        ("Ambient", "Music built from atmosphere and texture rather than melody or beat: slow, often "
         "beatless soundscapes meant to colour a room as much as to be listened to closely.", ()),
        ("Blues", "African-American music from the Deep South, built on the twelve-bar form, call and "
         "response and bent \"blue\" notes, with lyrics about hard times told with wit.", ()),
        ("Classical", "Western art music from the medieval era to today, written down and performed by "
         "orchestras, ensembles, soloists and choirs.", ("Classical music",)),
        ("Country", "American roots music from the rural South and West: story-driven songs, twang, and "
         "guitars, fiddle, banjo and pedal steel.", ()),
        ("Dance", "Music made for the dance floor, driven by a steady, prominent beat: disco and the club "
         "styles that followed it.", ("EDM",)),
        ("Easy Listening", "Smooth, gentle popular music: lush orchestral arrangements, lounge and mood "
         "music made for relaxing.", ()),
        ("Electronic", "Music made mainly with synthesizers, drum machines, samplers and computers, from "
         "studio experiments to club tracks and headphone listening.", ("Electronica",)),
        ("Experimental", "Music that pushes against the usual rules of form, tuning, structure or sound "
         "itself: the avant-garde, sound collage and free improvisation.", ("Avant-garde",)),
        ("Folk", "Traditional music handed down within communities, and newer music in that spirit: "
         "mostly acoustic songs about everyday life, history and protest.", ()),
        ("Hip Hop", "Rhymed, rhythmic vocals over beats built from samples, drum machines and turntables. "
         "Born at Bronx block parties in the 1970s.", ("Rap",)),
        ("Industrial & Noise", "Harsh, abrasive music: metallic percussion, heavy distortion, tape "
         "manipulation and confrontational themes.", ("Industrial",)),
        ("Jazz", "African-American music built on improvisation, swing and syncopation, rich harmony and "
         "the conversation between soloists and rhythm section.", ()),
        ("Metal", "Loud, heavy music built on distorted guitars and powerful drumming, prizing aggression, "
         "virtuosity and dark or epic themes.", ("Heavy metal",)),
        ("New Age", "Calm, meditative music for relaxation and reflection, often mixing acoustic "
         "instruments, synthesizers and sounds of nature.", ()),
        ("Pop", "Catchy, accessible songs built around hooks, verse and chorus, and polished production, "
         "made to reach the widest audience.", ()),
        ("Psychedelia", "Music that evokes altered states: swirling effects, drones, studio trickery and "
         "dreamlike lyrics.", ("Psychedelic", "Psych")),
        ("Punk", "Fast, raw and stripped back, with a do-it-yourself attitude, plus the post-punk and "
         "hardcore scenes that grew out of it.", ()),
        ("R&B & Soul", "Black American popular music centred on groove and vocal feeling: rhythm and blues, "
         "soul, funk and contemporary R&B.", ("R&B", "Rhythm and blues")),
        ("Reggae & Ska", "Jamaican popular music: ska's upbeat skank, rocksteady, reggae's offbeat rhythm "
         "and deep bass, and the dub and dancehall styles that followed.", ("Reggae",)),
        ("Regional & Traditional", "Music tied to a particular country, region or culture, such as "
         "flamenco, samba, highlife or qawwali.", ("World", "World music")),
        ("Rock", "Guitar-driven music grown out of 1950s rock and roll: electric guitar, bass, drums and a "
         "strong backbeat, and countless offshoots.", ()),
        ("Singer-Songwriter", "Personal, lyric-first songs written and sung by the same artist, often with "
         "just an acoustic guitar or piano.", ()),
        ("Spoken Word", "Recordings centred on the speaking voice: poetry readings, stand-up comedy, "
         "audiobooks, speeches and interviews.", ()),
        ("Stage & Screen", "Music written for the theatre, film, television and games: show tunes, cast "
         "recordings and scores.", ("Soundtrack", "Soundtracks", "Musical theatre")),
    ],
    "book": [
        ("Adventure", "Stories of journeys, quests and danger in which a hero is thrown into the unknown and the "
         "plot is driven by action and discovery.", ("Action and adventure", "Action-adventure")),
        ("Literary Fiction", "Fiction valued for its prose, character and ideas more than its plot "
         "mechanics; the classics and the prize lists live here.", ("Literary", "Literature")),
        ("Science Fiction", "Stories that ask \"what if?\" of science and technology: other worlds, other "
         "times, future societies and the people living in them.", ("Sci-fi", "SF")),
        ("Fantasy", "Stories set in invented worlds or built around magic, myth and the impossible.", ()),
        ("Horror", "Fiction meant to unsettle and frighten: the supernatural, the monstrous and the dread "
         "of what we can't explain.", ()),
        ("Mystery & Crime", "Stories built around a crime and its solving, or around the people who commit "
         "it.", ("Mystery", "Crime")),
        ("Thriller", "Fast-paced stories of danger and suspense in which the stakes keep rising.",
         ("Suspense",)),
        ("Romance", "Stories centred on a love story, with an emotionally satisfying ending.", ()),
        ("Historical Fiction", "Novels set in a real past, recreating its people, places and events.", ()),
        ("Comics & Graphic Novels", "Stories told in sequential art, from newspaper strips and superhero "
         "series to manga and book-length graphic novels.", ("Comics", "Graphic novel", "Graphic novels")),
        ("Poetry", "Writing that uses rhythm, sound, imagery and compression for its effect, in verse or "
         "prose poems.", ()),
        ("Plays", "Scripts written for performance on the stage.", ("Drama", "Theatre")),
        ("Children's & Young Adult", "Books written for young readers, from picture books to teen "
         "novels.", ("Children's", "Kids")),
        ("Nonfiction", "Writing about real people, events, places and ideas, meant to inform, argue or record "
         "rather than invent.", ("Non-fiction",)),
        ("Biography & Memoir", "True stories of real lives, told by the person who lived them or by "
         "someone else.", ("Biography",)),
        ("History", "Nonfiction about the past: events, eras, places and the people who shaped them.", ()),
        ("Science & Nature", "Nonfiction exploring the natural world and how science understands it.",
         ("Science",)),
        ("Philosophy & Religion", "Books about belief, meaning, ethics and how to live, from sacred texts "
         "to modern thinkers.", ("Philosophy", "Religion")),
        ("Society & Politics", "Nonfiction about how people live together: politics, economics, culture, "
         "true crime and current affairs.", ("Politics", "Society")),
        ("Arts & Culture", "Books about music, film, art, design, photography and the people who make "
         "them.", ("Arts", "Art")),
        ("Practical & Self-Help", "Books you use: cookbooks, guides, how-tos, travel and personal "
         "development.", ("Self-help", "How-to")),
    ],
    "movie": [
        ("Action", "Films driven by physical spectacle: fights, chases, stunts and explosions.", ()),
        ("Adventure", "Journeys into the unknown, quests and treasure hunts, usually in exotic places.", ()),
        ("Animation", "Films made frame by frame from drawings, models or computer graphics rather than "
         "live-action footage.", ("Animated",)),
        ("Comedy", "Films made to make you laugh, from slapstick to satire.", ()),
        ("Crime", "Films about criminals, the law and the line between them.", ()),
        ("Documentary", "Non-fiction films about real people, places and events.", ("Doc",)),
        ("Drama", "Character-driven stories of serious, emotional conflict.", ()),
        ("Fantasy", "Films of magic, myth and invented worlds.", ()),
        ("Horror", "Films made to frighten, disturb and unsettle.", ()),
        ("Musical", "Films where the story is told partly through song and dance, and films about music.",
         ("Music",)),
        ("Romance", "Films centred on a love story.", ("Romantic",)),
        ("Science Fiction", "Films built on speculative science and technology: space, the future, "
         "aliens, robots and time.", ("Sci-fi", "SF")),
        ("Thriller", "Films of suspense, tension and danger that keep you on the edge of your seat.",
         ("Suspense",)),
        ("War", "Films about armed conflict and its cost, on the battlefield and at home.", ()),
        ("Western", "Films set on the American frontier: outlaws, lawmen, settlers and wide-open "
         "country.", ()),
    ],
    "tv": [
        ("Action", "Shows driven by physical spectacle: fights, chases and danger.", ("Action & Adventure",)),
        ("Animation", "Shows made from drawings, models or computer graphics, for children or adults.",
         ("Animated", "Cartoon", "Cartoons")),
        ("Comedy", "Shows made to make you laugh: sitcoms, sketch shows and comic dramas.", ("Comedic",)),
        ("Crime", "Detectives, police, lawyers and criminals, on both sides of the law.", ("Police",)),
        ("Documentary", "Non-fiction series about real people, places and events.", ("Docuseries", "Factual")),
        ("Drama", "Character-driven stories of serious, emotional conflict, told over many episodes.", ()),
        ("Fantasy", "Shows of magic, myth and invented worlds.", ()),
        ("Horror", "Shows made to frighten, disturb and unsettle.", ()),
        ("Kids", "Shows made for children and families.", ("Children's", "Children", "Family", "Kids & Family")),
        ("Mystery", "Puzzles and secrets unravelled episode by episode.", ()),
        ("Reality", "Unscripted shows about real people: competitions, makeovers and life on camera.",
         ("Reality TV", "Reality television")),
        ("Romance", "Shows centred on love stories.", ("Romantic",)),
        ("Science Fiction", "Shows built on speculative science and technology: space, the future, aliens, "
         "robots and time.", ("Sci-fi", "SF", "Sci-Fi & Fantasy")),
        ("Talk & Variety", "Talk shows, late-night, sketch and variety shows, and game shows.",
         ("Talk", "Talk show", "Variety", "News")),
        ("Thriller", "Shows of suspense, tension and danger that keep you watching.", ("Suspense",)),
        ("War", "Shows about armed conflict and politics, on the battlefield and behind closed doors.",
         ("War & Politics", "Military")),
        ("Western", "Shows set on the American frontier.", ()),
    ],
    "game": [
        ("Action", "Games of reflexes and timing in which you fight, dodge and react in real time.", ()),
        ("Action-Adventure", "Combat mixed with exploration, puzzles and a story told across a large "
         "world.", ()),
        ("Adventure", "Story-led games of exploration, conversation and puzzle-solving, with little or no "
         "combat.", ()),
        ("Fighting", "One-on-one or small-group combat between characters with distinct move sets.", ()),
        ("Horror", "Games built to frighten, with scarce resources, vulnerability and dread.", ()),
        ("Platformer", "Games about running and jumping between platforms, with precise movement over "
         "obstacles.", ("Platform",)),
        ("Puzzle", "Games where solving problems with logic, patterns or physics is the main "
         "challenge.", ()),
        ("Racing", "Competitive driving or riding against the clock or other racers.", ()),
        ("Rhythm & Music", "Games played in time with music: hit the notes, dance or play along.",
         ("Rhythm", "Music")),
        ("Role-Playing", "Games where you develop a character or party through stats, gear and choices, "
         "usually across a long story.", ("RPG", "Role-playing game")),
        ("Sandbox & Survival", "Open-ended games of gathering, crafting and building, often just to "
         "stay alive.", ("Sandbox", "Survival")),
        ("Shooter", "Games built around aiming and shooting, in first or third person, or from above.",
         ()),
        ("Simulation", "Games that model real-world activities or systems, from flying planes to running "
         "a farm or a city.", ("Sim",)),
        ("Sports", "Games based on real or invented sports, played or managed.", ()),
        ("Strategy", "Games of planning and decision-making: armies, empires, economies and tactics.", ()),
    ],
}

SUB = {
    "music": [
        # Rock
        ("Alternative rock", ("Rock",), "Guitar rock that grew out of 1980s college radio and the "
         "independent scene, outside the mainstream sound of its day."),
        ("Indie rock", ("Alternative rock",), "Rock made on or in the spirit of independent labels, "
         "favouring personality and invention over polish."),
        ("Grunge", ("Alternative rock",), "Seattle's sludgy blend of punk energy and heavy riffs, with "
         "downcast lyrics."),
        ("Britpop", ("Alternative rock", "Pop"), "Mid-1990s British guitar pop, hooky and proudly "
         "British."),
        ("Shoegaze", ("Alternative rock", "Psychedelia"), "Walls of blurred, effects-drenched guitar with "
         "vocals buried in the mix."),
        ("Dream pop", ("Pop", "Alternative rock"), "Hazy, reverb-soaked pop with airy vocals and a soft "
         "focus."),
        ("Math rock", ("Indie rock",), "Intricate, rhythmically complex rock with odd time signatures and "
         "interlocking guitar parts."),
        ("Post-rock", ("Rock", "Experimental"), "Rock instruments used for texture and slow-building "
         "crescendos, usually without singing."),
        ("Psychedelic rock", ("Rock", "Psychedelia"), "Rock that aims to evoke altered states, with "
         "extended jams, feedback, studio effects and surreal lyrics."),
        ("Neo-psychedelia", ("Psychedelia", "Indie rock"), "Later bands reviving the colours and "
         "textures of 1960s psychedelia."),
        ("Space rock", ("Psychedelic rock",), "Long, droning, cosmic rock built on repetition and "
         "echo."),
        ("Acid rock", ("Psychedelic rock",), "The heavier, louder, more improvised end of 1960s "
         "psychedelic rock."),
        ("Progressive rock", ("Rock",), "Ambitious rock with long compositions, virtuoso playing and "
         "classical or jazz ambitions."),
        ("Art rock", ("Rock",), "Rock that treats the album as an art form, bringing in ideas from the "
         "avant-garde and fine art."),
        ("Krautrock", ("Rock", "Experimental"), "1970s West German experimental rock built on hypnotic, "
         "motorik rhythms and electronics."),
        ("Hard rock", ("Rock",), "Loud, riff-driven rock with heavy guitars and big choruses."),
        ("Stoner rock", ("Hard rock", "Psychedelia"), "Slow, fuzzed-out, bass-heavy riffing with a hazy "
         "psychedelic feel."),
        ("Blues rock", ("Rock", "Blues"), "Rock built on blues forms and blues guitar, played loud."),
        ("Folk rock", ("Rock", "Folk"), "Folk songs and songwriting played with electric rock "
         "instruments."),
        ("Country rock", ("Rock", "Country"), "Rock bands playing with country's twang, harmonies and "
         "pedal steel."),
        ("Southern rock", ("Rock",), "Rock from the American South mixing blues, country and boogie, "
         "often with twin lead guitars."),
        ("Garage rock", ("Rock",), "Raw, energetic, amateurish rock in the spirit of bands rehearsing in "
         "the garage."),
        ("Surf rock", ("Rock",), "Twangy, reverb-heavy instrumental guitar music from 1960s southern "
         "California."),
        ("Rock and roll", ("Rock",), "The 1950s original: rhythm and blues, country and boogie-woogie "
         "fused into a new teenage sound."),
        ("Glam rock", ("Rock",), "Flamboyant early-1970s rock of costumes, theatre and stomping "
         "hooks."),
        ("Pop rock", ("Rock", "Pop"), "Melodic, radio-friendly rock that leans towards pop "
         "songwriting."),
        ("Power pop", ("Pop", "Rock"), "Crunchy guitars, sweet harmonies and big hooks."),
        ("Jam band", ("Rock",), "Bands known for long improvised live performances that change night to "
         "night."),
        # Punk
        ("Punk rock", ("Punk",), "Short, fast, loud songs with three chords and an attitude."),
        ("Post-punk", ("Punk",), "The adventurous wave after punk, mixing its energy with art, funk, dub "
         "and electronics."),
        ("Hardcore punk", ("Punk",), "Faster, harder, more intense punk from early-1980s American "
         "underground scenes."),
        ("Pop punk", ("Punk", "Pop"), "Punk speed with bright melodies and catchy choruses."),
        ("Emo", ("Punk",), "Emotionally raw, confessional music grown out of the hardcore scene."),
        ("Ska punk", ("Punk", "Reggae & Ska"), "Punk energy with ska's upbeat rhythms and horns."),
        ("New wave", ("Post-punk", "Pop"), "Post-punk's catchier, more synth-friendly side, from the "
         "late 1970s on."),
        ("Riot grrrl", ("Punk",), "Feminist punk movement of the early 1990s."),
        # Metal
        ("Heavy metal", ("Metal",), "The original 1970s and 1980s metal sound: heavy riffs, soaring "
         "vocals and guitar solos."),
        ("Thrash metal", ("Metal",), "Fast, aggressive metal of rapid riffing, born from heavy metal and "
         "hardcore punk."),
        ("Death metal", ("Metal",), "Extreme metal with growled vocals, down-tuned guitars and blast-beat "
         "drumming."),
        ("Black metal", ("Metal",), "Extreme metal of shrieked vocals, tremolo-picked guitars and a raw, "
         "cold atmosphere."),
        ("Doom metal", ("Metal",), "Slow, heavy and mournful metal."),
        ("Sludge metal", ("Doom metal", "Hardcore punk"), "Doom's weight with hardcore's grime and "
         "aggression."),
        ("Progressive metal", ("Metal", "Progressive rock"), "Metal with complex structures, odd time "
         "signatures and technical playing."),
        ("Power metal", ("Metal",), "Fast, melodic, triumphant metal with epic, often fantastical "
         "themes."),
        ("Nu metal", ("Metal",), "Late-1990s metal blending down-tuned riffs with hip hop rhythms and "
         "rapping."),
        ("Metalcore", ("Metal", "Hardcore punk"), "Hardcore punk crossed with metal riffs and "
         "breakdowns."),
        ("Industrial metal", ("Metal", "Industrial & Noise"), "Metal riffs fused with industrial "
         "electronics and machine rhythms."),
        # Hip hop
        ("Jazz rap", ("Hip Hop", "Jazz"), "Hip hop built on jazz samples, or played with jazz musicians, "
         "often laid-back and thoughtful."),
        ("Boom bap", ("Hip Hop",), "Hard-hitting sampled drums and dusty loops; the classic East Coast "
         "sound."),
        ("Trap", ("Hip Hop",), "Southern hip hop of rattling hi-hats, booming 808 bass and dark "
         "synths."),
        ("Drill", ("Trap",), "Menacing, sliding-bass hip hop from Chicago and later London."),
        ("Gangsta rap", ("Hip Hop",), "Hard-edged rap about street life and crime."),
        ("Conscious hip hop", ("Hip Hop",), "Hip hop focused on social and political ideas."),
        ("Alternative hip hop", ("Hip Hop",), "Hip hop that steps outside the mainstream's sound or "
         "subject matter."),
        ("Abstract hip hop", ("Alternative hip hop", "Experimental"), "Dense, unconventional hip hop with "
         "surreal lyrics and unusual production."),
        ("Experimental hip hop", ("Alternative hip hop", "Experimental"), "Hip hop that pushes its beats "
         "and vocals into noisy, strange or avant-garde places."),
        ("Cloud rap", ("Hip Hop",), "Woozy, dreamy hip hop with hazy, ambient production."),
        ("East Coast hip hop", ("Hip Hop",), "Hip hop from New York and the US East Coast, known for "
         "dense lyricism."),
        ("West Coast hip hop", ("Hip Hop",), "Hip hop from California and the US West Coast."),
        ("G-funk", ("West Coast hip hop",), "Smooth, synth-laden 1990s West Coast hip hop built on "
         "P-Funk grooves."),
        ("Southern hip hop", ("Hip Hop",), "Hip hop from the American South: bass-heavy and "
         "bouncy."),
        ("Pop rap", ("Hip Hop", "Pop"), "Rap with pop hooks and sung choruses, built for the charts."),
        ("Instrumental hip hop", ("Hip Hop",), "Hip hop beats made to stand on their own, without a "
         "rapper."),
        ("Trip hop", ("Electronic", "Hip Hop"), "Slow, moody downtempo built on hip hop beats; born in "
         "1990s Bristol."),
        # Jazz
        ("Bebop", ("Jazz",), "Fast, complex 1940s small-group jazz of virtuoso improvising."),
        ("Hard bop", ("Bebop",), "Bebop with more blues, gospel and soul in it."),
        ("Cool jazz", ("Jazz",), "Relaxed, lighter-toned 1950s jazz with careful arrangements."),
        ("Modal jazz", ("Jazz",), "Jazz improvised over scales or modes rather than fast chord "
         "changes."),
        ("Free jazz", ("Jazz", "Experimental"), "Jazz that drops fixed harmony, tempo and form in "
         "favour of collective improvisation."),
        ("Jazz fusion", ("Jazz", "Rock"), "Jazz improvisation played with rock's electric instruments, "
         "volume and rhythms."),
        ("Swing", ("Jazz",), "The danceable big-band jazz of the 1930s and 1940s."),
        ("Big band", ("Jazz",), "Large jazz ensembles with sections of brass, reeds and rhythm."),
        ("Post-bop", ("Jazz",), "1960s jazz that kept bop's foundations but opened up its harmony and "
         "forms."),
        ("Spiritual jazz", ("Jazz",), "Searching, devotional jazz with roots in modal and free jazz."),
        ("Vocal jazz", ("Jazz",), "Jazz led by the singer: standards, scat and interpretation."),
        ("Smooth jazz", ("Jazz", "Easy Listening"), "Polished, mellow, radio-friendly jazz."),
        ("Latin jazz", ("Jazz", "Regional & Traditional"), "Jazz played with Afro-Cuban and Brazilian "
         "rhythms."),
        ("Acid jazz", ("Jazz", "R&B & Soul"), "Jazz mixed with funk, soul and hip hop grooves."),
        # R&B / soul
        ("Soul", ("R&B & Soul",), "Gospel-rooted, emotional singing over rhythm and blues "
         "grooves."),
        ("Funk", ("R&B & Soul",), "Groove music built on syncopated bass, choppy guitar and tight "
         "drums."),
        ("Neo-soul", ("Soul",), "Late-1990s soul revival mixing classic soul with hip hop and "
         "jazz."),
        ("Psychedelic soul", ("Soul", "Psychedelia"), "Late-1960s soul with psychedelic rock's sounds "
         "and studio experiments."),
        ("Contemporary R&B", ("R&B & Soul",), "Modern R&B with sleek, hip hop-influenced "
         "production."),
        ("Gospel", ("R&B & Soul",), "Christian music of the Black church, with powerful vocals and "
         "choirs."),
        ("Disco", ("Dance", "R&B & Soul"), "1970s dance music of four-on-the-floor beats, strings and "
         "basslines."),
        # Electronic and dance
        ("House", ("Dance", "Electronic"), "Four-on-the-floor dance music born in 1980s Chicago clubs."),
        ("Deep house", ("House",), "Soulful, warmer, jazzier house."),
        ("Techno", ("Dance", "Electronic"), "Repetitive, machine-driven dance music born in 1980s "
         "Detroit."),
        ("Trance", ("Dance", "Electronic"), "Euphoric dance music of building melodies and long "
         "breakdowns."),
        ("Drum and bass", ("Dance", "Electronic"), "Fast breakbeats over heavy basslines."),
        ("Dubstep", ("Electronic",), "Sparse, bass-heavy UK music in half-time rhythms."),
        ("UK garage", ("Dance", "Electronic"), "Shuffling, skippy UK dance music with soulful vocals."),
        ("IDM", ("Electronic",), "Intricate electronic music made more for listening than dancing."),
        ("Downtempo", ("Electronic",), "Slow, relaxed electronic music."),
        ("Synth-pop", ("Pop", "Electronic"), "Pop songs played on synthesizers and drum machines."),
        ("Synthwave", ("Electronic",), "Electronic music that recreates 1980s soundtracks and "
         "synths."),
        ("Electro", ("Electronic",), "Robotic, drum-machine funk from the early 1980s."),
        ("Breakbeat", ("Electronic",), "Dance music built on sampled or chopped-up drum breaks."),
        ("Glitch", ("Electronic", "Experimental"), "Music made from digital errors, skips and "
         "clicks."),
        ("Chillwave", ("Electronic", "Pop"), "Hazy, nostalgic, lo-fi synth pop."),
        ("Vaporwave", ("Electronic",), "Slowed, warped samples of 1980s and 1990s consumer music."),
        ("Hyperpop", ("Pop", "Electronic"), "Pop pushed to extremes: pitched-up vocals, maximal "
         "production and abrupt changes."),
        ("Eurodance", ("Dance", "Pop"), "1990s European club pop of big hooks and pounding beats."),
        ("Dance-pop", ("Dance", "Pop"), "Pop songs built for dancing."),
        # Pop
        ("Art pop", ("Pop",), "Pop that borrows ideas from art and the avant-garde."),
        ("Indie pop", ("Pop",), "Pop on independent labels or in that spirit: jangly and handmade."),
        ("Baroque pop", ("Pop",), "Pop with orchestral and classical arrangements."),
        ("Chamber pop", ("Baroque pop",), "Intimate pop arranged for strings, horns and "
         "woodwinds."),
        ("Sunshine pop", ("Pop",), "Bright, harmony-rich late-1960s pop."),
        ("Bedroom pop", ("Indie pop",), "Lo-fi pop made at home."),
        ("Sophisti-pop", ("Pop",), "Polished, jazz-tinged 1980s pop."),
        ("Psychedelic pop", ("Pop", "Psychedelia"), "Pop songs dressed in psychedelic sounds."),
        ("K-pop", ("Pop", "Regional & Traditional"), "South Korean pop with high production values, "
         "choreography and idol groups."),
        ("J-pop", ("Pop", "Regional & Traditional"), "Japanese popular music."),
        ("Teen pop", ("Pop",), "Pop made for and marketed to teenagers."),
        ("Bubblegum", ("Pop",), "Upbeat, sugary pop aimed at a young audience."),
        # Folk, country, blues
        ("Contemporary folk", ("Folk",), "Folk-style songwriting from the 1960s revival onwards."),
        ("Indie folk", ("Folk", "Indie rock"), "Folk-leaning songwriting from the indie world."),
        ("Freak folk", ("Folk", "Psychedelia"), "Strange, psychedelic, unconventional folk."),
        ("Chamber folk", ("Folk",), "Folk arranged with strings and orchestral instruments."),
        ("Traditional folk", ("Folk",), "Old songs handed down through generations."),
        ("Celtic", ("Folk", "Regional & Traditional"), "Traditional music of Ireland, Scotland and "
         "Brittany."),
        ("Americana", ("Folk", "Country"), "American roots music mixing folk, country, blues and "
         "rock."),
        ("Bluegrass", ("Country",), "Fast, acoustic string-band music from Appalachia with high, lonesome "
         "harmonies."),
        ("Alt-country", ("Country",), "Country played with an independent or punk attitude."),
        ("Outlaw country", ("Country",), "1970s country rebelling against the polished Nashville "
         "sound."),
        ("Honky tonk", ("Country",), "Barroom country with a steady beat and plain-spoken lyrics."),
        ("Country pop", ("Country", "Pop"), "Country with a pop sheen, built for wider radio."),
        ("Delta blues", ("Blues",), "Early acoustic blues from the Mississippi Delta."),
        ("Chicago blues", ("Blues",), "Electrified, band-based blues from post-war Chicago."),
        ("Electric blues", ("Blues",), "Blues played on amplified guitar."),
        # Classical
        ("Baroque", ("Classical",), "Ornate, contrapuntal music from about 1600 to 1750."),
        ("Romantic", ("Classical",), "Expressive, emotional 19th-century classical music."),
        ("Modern classical", ("Classical",), "Classical music of the 20th and 21st centuries."),
        ("Minimalism", ("Classical", "Experimental"), "Music built from small, repeating patterns that "
         "shift slowly."),
        ("Opera", ("Classical", "Stage & Screen"), "Drama set entirely to music and sung by "
         "characters."),
        ("Chamber music", ("Classical",), "Classical music for small groups, one player per "
         "part."),
        ("Choral", ("Classical",), "Music for choir."),
        # Reggae and ska
        ("Ska", ("Reggae & Ska",), "Upbeat early-1960s Jamaican music with an offbeat guitar skank and "
         "horns."),
        ("Rocksteady", ("Reggae & Ska",), "The slower, soulful step between ska and reggae."),
        ("Roots reggae", ("Reggae & Ska",), "Spiritual, socially conscious 1970s reggae."),
        ("Dub", ("Reggae & Ska",), "Reggae remixed into echo, reverb, drums and bass."),
        ("Dancehall", ("Reggae & Ska",), "Digital, rhythm-heavy Jamaican music for the dance, with "
         "toasting vocals."),
        ("Two-tone", ("Ska",), "Late-1970s British ska revival."),
        # Experimental, industrial, ambient
        ("Noise", ("Industrial & Noise", "Experimental"), "Music made from noise, feedback and "
         "distortion."),
        ("Drone", ("Experimental", "Ambient"), "Sustained tones that change slowly or not at all."),
        ("Sound collage", ("Experimental",), "Music assembled from fragments of recordings."),
        ("Musique concrète", ("Experimental",), "Compositions built from recorded and manipulated "
         "sounds."),
        ("Free improvisation", ("Experimental",), "Music improvised with no agreed structure."),
        ("Industrial rock", ("Rock", "Industrial & Noise"), "Rock band playing with industrial's machine "
         "rhythms and noise."),
        ("EBM", ("Industrial & Noise", "Electronic"), "Electronic body music: hard, sequenced, "
         "danceable industrial."),
        ("Dark ambient", ("Ambient",), "Ominous, brooding ambient music."),
        ("Space ambient", ("Ambient",), "Ambient music evoking outer space."),
        # Regional
        ("Afrobeat", ("Regional & Traditional", "Jazz"), "Fela Kuti's fusion of West African music, funk "
         "and jazz."),
        ("Afrobeats", ("Regional & Traditional", "Pop"), "Contemporary West African pop."),
        ("Bossa nova", ("Regional & Traditional", "Jazz"), "Gentle, jazz-tinged Brazilian samba."),
        ("Samba", ("Regional & Traditional",), "Brazilian music of syncopated rhythm, made for "
         "carnival."),
        ("Flamenco", ("Regional & Traditional",), "Passionate Andalusian song, guitar and dance."),
        ("Highlife", ("Regional & Traditional",), "Ghanaian popular music with guitar melodies and "
         "horns."),
        ("Reggaeton", ("Regional & Traditional", "Hip Hop"), "Latin urban music built on the dembow "
         "rhythm."),
        ("Salsa", ("Regional & Traditional",), "Latin dance music rooted in Cuban son."),
        ("Cumbia", ("Regional & Traditional",), "Colombian dance music with a loping rhythm."),
        ("Fado", ("Regional & Traditional",), "Portuguese songs of longing."),
        ("Latin", ("Regional & Traditional",), "Popular music from Latin America and Spain."),
        # Stage, spoken word, easy listening, ambient
        ("Film score", ("Stage & Screen",), "Instrumental music composed for a film."),
        ("Video game music", ("Stage & Screen",), "Music composed for video games."),
        ("Show tunes", ("Stage & Screen",), "Songs from stage musicals."),
        ("Cast recording", ("Stage & Screen",), "A recording of a musical's songs by its cast."),
        ("Comedy", ("Spoken Word",), "Recorded stand-up and comedy albums."),
        ("Audiobook", ("Spoken Word",), "A book read aloud."),
        ("Lounge", ("Easy Listening",), "Relaxed, cocktail-hour music."),
        ("Exotica", ("Easy Listening",), "1950s easy listening evoking imagined faraway places."),
        # Classical forms and movements
        ("Baroque music", ("Baroque",), "Music of the Baroque era, about 1600 to 1750."),
        ("Concerto", ("Classical",), "A work for a solo instrument (or a few) set against an orchestra."),
        ("Symphony", ("Classical",), "A large-scale work for orchestra, usually in several movements."),
        ("Orchestral", ("Classical",), "Music written for a full orchestra."),
        ("Orchestra", ("Orchestral",), "Recordings by or featuring a symphony orchestra."),
        ("Overture", ("Orchestral",), "An orchestral opening to an opera or play, or a stand-alone concert piece."),
        ("Tone poem", ("Orchestral",), "A one-movement orchestral piece that tells a story or paints a scene."),
        ("Fugue", ("Baroque",), "A piece built from one theme taken up in turn by several voices."),
        ("Prelude", ("Classical",), "A short piece that introduces a larger work, or stands on its own."),
        ("Nocturne", ("Romantic",), "A dreamy, night-inspired piece, often for solo piano."),
        ("Impressionism", ("Classical",), "Late-19th and early-20th-century music of colour and atmosphere, as "
         "in Debussy and Ravel."),
        ("New music", ("Modern classical",), "Recently composed concert music, often experimental."),
        ("Modern", ("Classical",), "Classical music of the 20th century and after."),
        ("Ballet", ("Classical", "Stage & Screen"), "Music written for ballet."),
        ("Verismo", ("Opera",), "Late-19th-century Italian opera of realistic, everyday drama."),
        ("Passion", ("Choral",), "A sacred setting of the Passion story for voices and orchestra."),
        ("Light music", ("Easy Listening", "Classical"), "Short, tuneful orchestral pieces for easy enjoyment."),
        # Folk and roots
        ("Yiddish folksong", ("Folk", "Regional & Traditional"), "Traditional songs of Ashkenazi Jewish "
         "communities, sung in Yiddish."),
        ("Old-time", ("Folk", "Country"), "Fiddle-and-banjo string-band music from Appalachia, older than "
         "bluegrass."),
        ("Appalachian folk", ("Folk",), "Traditional songs and ballads from the Appalachian mountains."),
        ("American folk", ("Folk",), "Traditional and revival folk from the United States."),
        ("Work song", ("Folk",), "Songs sung to keep time and spirits up during physical work."),
        ("Spiritual", ("Folk", "Gospel"), "Religious songs created by enslaved African Americans."),
        ("Ballad", ("Folk",), "A song that tells a story, usually in simple verses."),
        ("American primitivism", ("Folk",), "Solo steel-string guitar music blending folk, blues and raga."),
        ("Zydeco", ("Regional & Traditional",), "Accordion-driven dance music of Louisiana's Creole "
         "communities."),
        ("Tuvan throat singing", ("Regional & Traditional", "Folk"), "Singing several pitches at once, from "
         "Tuva in southern Siberia."),
        ("Taiko", ("Regional & Traditional",), "Japanese ensemble drumming."),
        # Regional
        ("Brazilian music", ("Regional & Traditional",), "Popular and traditional music of Brazil."),
        ("MPB", ("Brazilian music",), "Música popular brasileira: sophisticated Brazilian pop after bossa "
         "nova."),
        ("Afoxe", ("Brazilian music",), "Afro-Brazilian carnival music from Bahia."),
        ("Axe", ("Brazilian music",), "Upbeat carnival pop from Salvador, Bahia."),
        ("Batucada", ("Samba",), "Percussion-only samba played by large drum groups."),
        ("Caribbean music", ("Regional & Traditional",), "Music from the islands of the Caribbean."),
        ("Arabic music", ("Regional & Traditional",), "Music of the Arab world, built on maqam modes."),
        ("Arabic folk", ("Arabic music", "Folk"), "Traditional songs of the Arab world."),
        ("Kurdish music", ("Regional & Traditional",), "Music of the Kurdish people."),
        ("Turkish folk", ("Folk", "Regional & Traditional"), "Traditional music of Anatolia."),
        ("Irish folk", ("Celtic",), "Traditional songs and dance tunes of Ireland."),
        ("Celtic folk", ("Celtic",), "Folk music of the Celtic nations."),
        ("African folk", ("Folk", "Regional & Traditional"), "Traditional music of African communities."),
        ("Japanese folk", ("Folk", "Regional & Traditional"), "Traditional songs of Japan."),
        ("Hispanic American music", ("Latin",), "Music of Hispanic communities in the United States."),
        ("Mariachi", ("Latin",), "Mexican ensemble music of violins, trumpets and guitars."),
        ("Bolero", ("Latin",), "Slow, romantic Latin ballads."),
        ("South African music", ("Regional & Traditional",), "Popular and traditional music of South "
         "Africa."),
        ("Isicathamiya", ("South African music",), "Soft, close-harmony Zulu a cappella singing."),
        ("Mbube", ("Isicathamiya",), "Powerful Zulu a cappella singing; the root of isicathamiya."),
        ("Mbaqanga", ("South African music",), "Driving South African township pop with bass and "
         "guitar."),
        ("Township jive", ("Mbaqanga",), "Bouncy South African township dance music."),
        ("Famo", ("South African music",), "Accordion-led music from Lesotho and its migrant workers."),
        ("Soukous", ("Regional & Traditional",), "Congolese dance music of fast, ringing guitars."),
        ("Worldbeat", ("Regional & Traditional", "Pop"), "Western pop blended with music from around the "
         "world."),
        ("Chanson", ("Regional & Traditional", "Singer-Songwriter"), "French song centred on lyrics and "
         "delivery."),
        ("Chanson réaliste", ("Chanson",), "1920s–40s French songs of hard lives in the city."),
        # Stage & screen
        ("Film soundtrack", ("Stage & Screen",), "Music from a film, both score and songs."),
        ("Television music", ("Stage & Screen",), "Theme tunes and music written for television."),
        ("Spaghetti western", ("Film score",), "Twangy, operatic scores for 1960s Italian westerns."),
        ("Cabaret", ("Stage & Screen",), "Intimate, theatrical songs for nightclub performance."),
        ("Music hall", ("Stage & Screen",), "British popular theatre songs of the Victorian and Edwardian "
         "eras."),
        # Spoken word
        ("Interview", ("Spoken Word",), "Recorded conversations and interviews."),
        ("Poetry", ("Spoken Word",), "Poems read aloud."),
        ("Beat poetry", ("Poetry",), "Readings by the Beat writers, often with jazz."),
        ("Satire", ("Comedy",), "Humour that mocks its targets."),
        ("Musical parody", ("Comedy",), "Songs that spoof other songs and styles."),
        # Experimental and ambient
        ("Field recording", ("Experimental",), "Sounds recorded outside the studio, as they happen."),
        ("Nature recordings", ("Field recording", "New Age"), "Recordings of natural places and "
         "weather."),
        ("Animal sounds", ("Nature recordings",), "Recordings of birds, whales and other animals."),
        ("Soundscape", ("Ambient", "Experimental"), "Immersive pieces built from environmental sound."),
        ("Plunderphonics", ("Sound collage",), "Music built from recognisable samples of other "
         "recordings."),
        ("Comfy synth", ("Electronic", "Ambient"), "Warm, gentle, homemade-sounding synthesizer music."),
        ("Sequencer & tracker", ("Electronic",), "Music made in tracker software, from the demoscene and "
         "games."),
        ("Moogsploitation", ("Electronic", "Easy Listening"), "1960s–70s cover albums played on Moog "
         "synthesizers."),
        ("Indietronica", ("Electronic", "Indie pop"), "Indie songwriting with electronic production."),
        # Pop and vocal
        ("Adult contemporary", ("Pop", "Easy Listening"), "Soft, polished pop for grown-up radio."),
        ("Electropop", ("Synth-pop",), "Pop built mainly on synthesizers and drum machines."),
        ("Brill Building", ("Pop",), "Early-1960s New York songwriting factory pop."),
        ("Vocal group", ("Pop",), "Groups built around blended voices."),
        ("Close harmony", ("Vocal group",), "Singers in tightly voiced harmony."),
        ("Doo-wop", ("Vocal group", "R&B & Soul"), "1950s vocal-group R&B of harmonies and nonsense "
         "syllables."),
        ("Standards", ("Vocal jazz", "Easy Listening"), "Classic popular songs from the Great American "
         "Songbook."),
        ("Hi-NRG", ("Dance",), "Fast, high-energy 1980s club music."),
        ("Boogie", ("Funk", "Dance"), "Early-1980s post-disco dance-funk."),
        ("Minneapolis sound", ("Funk", "Pop"), "Prince's mix of funk, synths and rock."),
        ("Motown", ("Soul",), "Detroit soul with pop hooks, from the Motown label."),
        ("Motown sound", ("Soul",), "Detroit soul with pop hooks, from the Motown label."),
        ("Ragtime", ("Jazz",), "Syncopated piano music from around 1900."),
        ("Christmas music", (), "Songs and pieces for the Christmas season."),
        # Rock and its scenes
        ("Beat", ("Rock", "Pop"), "Early-1960s British guitar pop inspired by rock and roll."),
        ("Merseybeat", ("Beat",), "Beat music from Liverpool."),
        ("Freakbeat", ("Beat", "Psychedelia"), "Harder, fuzzier mid-1960s British beat."),
        ("Rockabilly", ("Rock and roll", "Country"), "1950s rock and roll with a country twang."),
        ("AOR", ("Rock",), "Album-oriented rock: polished, melodic rock built for FM radio."),
        ("Heartland rock", ("Rock",), "Plain-spoken American rock about ordinary lives."),
        ("Jersey Shore sound", ("Heartland rock",), "Bar-band rock from the New Jersey shore, with sax and "
         "big choruses."),
        ("Big music", ("Alternative rock",), "Anthemic, widescreen 1980s British and Irish rock."),
        ("Baggy", ("Alternative rock", "Dance"), "Manchester's late-1980s mix of indie guitar and dance "
         "beats."),
        ("Grebo", ("Alternative rock",), "Scruffy, sample-heavy late-1980s British indie."),
        ("C86", ("Indie pop",), "Jangly mid-1980s British indie pop."),
        ("Paisley Underground", ("Neo-psychedelia", "Alternative rock"), "1980s Los Angeles bands reviving "
         "1960s psychedelia."),
        ("Garage psych", ("Garage rock", "Psychedelic rock"), "Raw 1960s garage bands going "
         "psychedelic."),
        ("Heavy psych", ("Psychedelic rock", "Hard rock"), "Loud, fuzzy, riff-heavy psychedelic rock."),
        ("Vocal surf", ("Surf rock", "Pop"), "Surf music with sunny vocal harmonies."),
        ("Neo-prog", ("Progressive rock",), "1980s revival of 1970s progressive rock."),
        ("Symphonic prog", ("Progressive rock",), "Progressive rock with orchestral grandeur."),
        ("Noise rock", ("Alternative rock", "Industrial & Noise"), "Rock built on abrasive noise and "
         "distortion."),
        ("Pigfuck", ("Noise rock",), "Ugly, confrontational 1980s American noise rock."),
        ("Post-hardcore", ("Hardcore punk",), "Hardcore that grew more complex and experimental."),
        ("Sass", ("Post-hardcore",), "Flamboyant, spazzy post-hardcore."),
        ("Crossover thrash", ("Thrash metal", "Hardcore punk"), "Hardcore punk and thrash metal "
         "combined."),
        ("Dance-punk", ("Post-punk", "Dance"), "Post-punk with dance rhythms."),
        ("Coldwave", ("Post-punk",), "Cold, minimal French and Belgian post-punk."),
        ("Ethereal wave", ("Post-punk", "Dream pop"), "Gothic rock's dreamy, atmospheric side."),
        ("Digital fusion", ("Jazz fusion",), "1980s fusion played with digital synthesizers."),
        ("Nashville sound", ("Country",), "Late-1950s country smoothed with strings and backing "
         "choirs."),
        ("Countrypolitan", ("Nashville sound",), "Lush, orchestrated late-1960s country."),
        ("Western", ("Country",), "Cowboy songs and western swing."),
        ("Dirty South", ("Southern hip hop",), "Heavy, bass-driven hip hop from the American South."),
    ],
    "book": [
        ("Classics", ("Literary Fiction",), "Long-established works still read generations later."),
        ("Magical realism", ("Literary Fiction", "Fantasy"), "Realistic stories in which magical things "
         "happen as if they were ordinary."),
        ("Satire", ("Literary Fiction",), "Fiction that mocks its targets to expose them."),
        ("Coming-of-age", ("Literary Fiction",), "Stories of growing up."),
        ("Short stories", ("Literary Fiction",), "Collections of short fiction."),
        ("Southern Gothic", ("Literary Fiction", "Horror"), "Dark, grotesque fiction set in the American "
         "South."),
        ("Hard science fiction", ("Science Fiction",), "Science fiction that takes scientific accuracy "
         "seriously."),
        ("Space opera", ("Science Fiction",), "Sweeping adventure and drama across space."),
        ("Cyberpunk", ("Science Fiction",), "High tech and low life: hackers, corporations and "
         "cities of neon."),
        ("Dystopian", ("Science Fiction",), "Stories set in oppressive or broken societies."),
        ("Post-apocalyptic", ("Science Fiction",), "Stories of survival after civilisation ends."),
        ("Time travel", ("Science Fiction",), "Stories of moving through time and its paradoxes."),
        ("Epic fantasy", ("Fantasy",), "Large-scale quests across fully imagined worlds."),
        ("High fantasy", ("Fantasy",), "Fantasy set wholly in an invented world."),
        ("Urban fantasy", ("Fantasy",), "Magic in modern cities."),
        ("Dark fantasy", ("Fantasy", "Horror"), "Fantasy with horror's darkness and menace."),
        ("Sword and sorcery", ("Fantasy",), "Swashbuckling adventures of warriors and wizards."),
        ("Mythology", ("Fantasy", "Philosophy & Religion"), "Myths and legends, and their "
         "retellings."),
        ("Gothic", ("Horror",), "Gloomy settings, family secrets and the supernatural."),
        ("Cosmic horror", ("Horror",), "Horror of vast, indifferent forces beyond understanding."),
        ("Supernatural", ("Horror",), "Ghosts, demons and the uncanny."),
        ("Detective fiction", ("Mystery & Crime",), "A detective investigates and solves the "
         "crime."),
        ("Cozy mystery", ("Mystery & Crime",), "Gentle mysteries with an amateur sleuth and little "
         "gore."),
        ("Police procedural", ("Mystery & Crime",), "Crime stories following police at work."),
        ("Noir", ("Mystery & Crime",), "Bleak, cynical crime stories."),
        ("True crime", ("Society & Politics", "Mystery & Crime"), "Nonfiction about real crimes."),
        ("Psychological thriller", ("Thriller",), "Suspense built on unstable minds and unreliable "
         "narrators."),
        ("Spy fiction", ("Thriller",), "Espionage and intelligence work."),
        ("Legal thriller", ("Thriller",), "Suspense set around lawyers and the courts."),
        ("Contemporary romance", ("Romance",), "Love stories set in the present day."),
        ("Historical romance", ("Romance", "Historical Fiction"), "Love stories set in the past."),
        ("Manga", ("Comics & Graphic Novels",), "Japanese comics."),
        ("Superhero", ("Comics & Graphic Novels",), "Stories of costumed heroes with powers."),
        ("Graphic memoir", ("Comics & Graphic Novels", "Biography & Memoir"), "True life stories told "
         "in comics form."),
        ("Picture book", ("Children's & Young Adult",), "Illustrated books for young children."),
        ("Middle grade", ("Children's & Young Adult",), "Novels for readers aged about eight to "
         "twelve."),
        ("Young adult", ("Children's & Young Adult",), "Novels for teenage readers."),
        ("Memoir", ("Biography & Memoir",), "A writer's account of part of their own life."),
        ("Autobiography", ("Biography & Memoir",), "A writer's account of their whole life."),
        ("Military history", ("History",), "Wars, battles and armies."),
        ("Popular science", ("Science & Nature",), "Science explained for general readers."),
        ("Nature writing", ("Science & Nature",), "Writing about the natural world and our place in "
         "it."),
        ("Psychology", ("Science & Nature",), "The science of mind and behaviour."),
        ("Economics", ("Society & Politics",), "How money, markets and work function."),
        ("Essays", ("Literary Fiction",), "Short nonfiction pieces on a theme."),
        ("Music", ("Arts & Culture",), "Books about music and musicians."),
        ("Film", ("Arts & Culture",), "Books about film and filmmakers."),
        ("Cookbook", ("Practical & Self-Help",), "Recipes and cooking."),
        ("Travel", ("Practical & Self-Help",), "Travel guides and writing about places."),
    ],
    "movie": [
        ("Martial arts", ("Action",), "Action built around hand-to-hand combat."),
        ("Superhero", ("Action", "Science Fiction"), "Costumed heroes with extraordinary powers."),
        ("Disaster", ("Action",), "Survival against a large-scale catastrophe."),
        ("Spy", ("Action", "Thriller"), "Espionage, secret agents and gadgets."),
        ("Swashbuckler", ("Adventure", "Action"), "Sword fights, pirates and daring rescues."),
        ("Epic", ("Adventure", "Drama"), "Grand stories told on a vast scale."),
        ("Computer animation", ("Animation",), "Animation made with 3D computer graphics."),
        ("Anime", ("Animation",), "Japanese animation."),
        ("Stop-motion", ("Animation",), "Animation of physical models moved frame by frame."),
        ("Romantic comedy", ("Comedy", "Romance"), "Love stories played for laughs."),
        ("Black comedy", ("Comedy",), "Comedy drawn from dark or taboo subjects."),
        ("Satire", ("Comedy",), "Comedy that mocks to make a point."),
        ("Parody", ("Comedy",), "Comedy that spoofs other films or genres."),
        ("Slapstick", ("Comedy",), "Physical comedy: pratfalls, chases and sight gags."),
        ("Mockumentary", ("Comedy", "Documentary"), "Fiction filmed as if it were a documentary."),
        ("Heist", ("Crime", "Thriller"), "A team plans and pulls off a robbery."),
        ("Gangster", ("Crime",), "Organised crime and the people inside it."),
        ("Film noir", ("Crime", "Drama"), "Shadowy 1940s and 1950s crime films full of fatalism."),
        ("Neo-noir", ("Film noir",), "Later films revisiting noir's style and themes."),
        ("Nature documentary", ("Documentary",), "Documentaries about wildlife and the natural "
         "world."),
        ("Music documentary", ("Documentary", "Musical"), "Documentaries about musicians and music."),
        ("Concert film", ("Musical",), "A filmed live performance."),
        ("Coming-of-age", ("Drama",), "Stories of growing up."),
        ("Biopic", ("Drama",), "The dramatised life story of a real person."),
        ("Period drama", ("Drama",), "Drama set in the past, with its costumes and manners."),
        ("Courtroom drama", ("Drama",), "Drama set around a trial."),
        ("Psychological drama", ("Drama",), "Drama focused on the inner lives of its characters."),
        ("Space opera", ("Science Fiction", "Adventure"), "Grand adventure across space."),
        ("Cyberpunk", ("Science Fiction",), "Hackers, megacorporations and neon-lit futures."),
        ("Dystopian", ("Science Fiction",), "Oppressive or broken future societies."),
        ("Time travel", ("Science Fiction",), "Stories of moving through time."),
        ("Epic fantasy", ("Fantasy",), "Quests across invented worlds on a grand scale."),
        ("Fairy tale", ("Fantasy",), "Folk tales and their retellings."),
        ("Sword and sorcery", ("Fantasy", "Action"), "Warriors, wizards and monsters."),
        ("Slasher", ("Horror",), "A killer stalks and picks off victims one by one."),
        ("Supernatural horror", ("Horror",), "Ghosts, demons and possession."),
        ("Body horror", ("Horror",), "Horror of the body's transformation or destruction."),
        ("Folk horror", ("Horror",), "Rural horror of old rituals and pagan beliefs."),
        ("Found footage", ("Horror",), "Horror presented as recovered real recordings."),
        ("Zombie", ("Horror",), "The dead rise and hunt the living."),
        ("Psychological thriller", ("Thriller",), "Suspense built on unstable minds and deception."),
        ("Political thriller", ("Thriller",), "Suspense set around power, conspiracy and "
         "government."),
        ("War drama", ("War", "Drama"), "Personal stories set during wartime."),
        ("Spaghetti western", ("Western",), "Westerns made by Italian directors in the 1960s."),
        ("Revisionist western", ("Western",), "Westerns that question the genre's myths."),
        ("Jukebox musical", ("Musical",), "A musical built from existing popular songs."),
    ],
    "tv": [
        ("Sitcom", ("Comedy",), "Situation comedy: the same characters in a familiar setting, week after week."),
        ("Sketch comedy", ("Comedy", "Talk & Variety"), "Short comic scenes, usually by a regular troupe."),
        ("Comedy drama", ("Comedy", "Drama"), "Funny and serious in equal measure."),
        ("Mockumentary", ("Comedy", "Documentary"), "Fiction filmed as if it were a documentary."),
        ("Animated sitcom", ("Animation", "Comedy"), "Sitcoms in animation, often for adults."),
        ("Anime", ("Animation",), "Japanese animated series."),
        ("Adult animation", ("Animation",), "Animated shows made for grown-up audiences."),
        ("Police procedural", ("Crime",), "Following the police step by step through investigations."),
        ("Legal drama", ("Drama", "Crime"), "Lawyers, courtrooms and cases."),
        ("True crime", ("Crime", "Documentary"), "Real crimes, investigated on screen."),
        ("Medical drama", ("Drama",), "Doctors, nurses and the life-and-death decisions of a hospital."),
        ("Period drama", ("Drama",), "Stories set in an earlier era, often in grand costumes."),
        ("Political drama", ("Drama", "War"), "Power, politics and the people who chase it."),
        ("Teen drama", ("Drama",), "Growing up: school, friendship, love and family."),
        ("Soap opera", ("Drama", "Romance"), "Long-running, many-stranded stories of everyday lives."),
        ("Miniseries", ("Drama",), "A complete story told in a single, limited run."),
        ("Anthology", ("Drama",), "A new story, and often a new cast, each episode or season."),
        ("Supernatural", ("Fantasy", "Horror"), "Ghosts, demons and the unexplained in the everyday world."),
        ("Space opera", ("Science Fiction",), "Adventures across the stars, often on a grand scale."),
        ("Cyberpunk", ("Science Fiction",), "High tech, low life: hackers, corporations and neon cities."),
        ("Dystopian", ("Science Fiction",), "Societies gone badly wrong."),
        ("Nature documentary", ("Documentary",), "The natural world and the creatures in it."),
        ("Docudrama", ("Documentary", "Drama"), "Real events, dramatised."),
        ("Game show", ("Talk & Variety", "Reality"), "Contestants playing for prizes."),
        ("Talk show", ("Talk & Variety",), "Hosts, guests and conversation."),
        ("Late-night", ("Talk & Variety", "Comedy"), "Late-evening talk and comedy shows."),
        ("Reality competition", ("Reality",), "Contestants competing, eliminated week by week."),
        ("Cooking", ("Reality",), "Cooking shows and competitions."),
        ("Spy", ("Thriller", "Action"), "Espionage, secret agents and double lives."),
        ("Psychological thriller", ("Thriller",), "Suspense built inside the characters' minds."),
        ("Preschool", ("Kids",), "Shows for the youngest viewers."),
    ],
    "game": [
        ("Hack and slash", ("Action",), "Melee combat against waves of enemies."),
        ("Beat 'em up", ("Action", "Fighting"), "Brawling your way through crowds of enemies."),
        ("Character action", ("Action",), "Stylish, combo-driven combat with a single hero."),
        ("Metroidvania", ("Platformer", "Action-Adventure"), "One interconnected map that opens up as you "
         "gain new abilities."),
        ("Stealth", ("Action-Adventure",), "Sneaking past or quietly taking out enemies."),
        ("Open world", ("Action-Adventure",), "A large world you can explore freely."),
        ("Point-and-click", ("Adventure",), "Adventure games played by clicking on scenes and "
         "objects."),
        ("Visual novel", ("Adventure",), "Interactive stories told through text and illustrations."),
        ("Walking simulator", ("Adventure",), "Story-driven exploration with little challenge."),
        ("Interactive fiction", ("Adventure",), "Text-based story games."),
        ("Survival horror", ("Horror", "Action-Adventure"), "Horror where ammunition and health are "
         "scarce."),
        ("Psychological horror", ("Horror",), "Horror that plays on the mind."),
        ("2D platformer", ("Platformer",), "Side-scrolling platform games."),
        ("3D platformer", ("Platformer",), "Platform games in three-dimensional spaces."),
        ("Puzzle platformer", ("Platformer", "Puzzle"), "Platforming built around puzzles."),
        ("Match-three", ("Puzzle",), "Swap tiles to line up three or more."),
        ("Kart racing", ("Racing",), "Cartoon racing with items and weapons."),
        ("Sim racing", ("Racing", "Simulation"), "Racing that aims for realistic handling."),
        ("Arcade racing", ("Racing",), "Fast, forgiving racing built for fun over realism."),
        ("Action RPG", ("Role-Playing", "Action"), "Character growth with real-time combat."),
        ("Soulslike", ("Action RPG",), "Demanding combat, sparse checkpoints and cryptic worlds, after "
         "Dark Souls."),
        ("JRPG", ("Role-Playing",), "Japanese role-playing games, often with party-based, turn-based "
         "combat."),
        ("CRPG", ("Role-Playing",), "Computer role-playing games rooted in tabletop rules and deep "
         "choices."),
        ("MMORPG", ("Role-Playing",), "Online role-playing worlds shared by thousands of players."),
        ("Tactical RPG", ("Role-Playing", "Strategy"), "Role-playing with turn-based battles on a "
         "grid."),
        ("Roguelike", ("Role-Playing",), "Procedurally generated runs where death is permanent."),
        ("Roguelite", ("Roguelike",), "Roguelike runs with progress that carries over."),
        ("First-person shooter", ("Shooter",), "Shooting seen through the character's eyes."),
        ("Third-person shooter", ("Shooter",), "Shooting with the camera behind the character."),
        ("Battle royale", ("Shooter",), "Last player standing on a shrinking map."),
        ("Hero shooter", ("Shooter",), "Team shooters with distinct heroes and abilities."),
        ("Shoot 'em up", ("Shooter", "Action"), "Fly and shoot through waves of enemies and "
         "bullets."),
        ("Life simulation", ("Simulation",), "Managing a character's day-to-day life."),
        ("Farming sim", ("Life simulation",), "Grow crops, raise animals and build a community."),
        ("City builder", ("Simulation", "Strategy"), "Plan and manage a growing city."),
        ("Flight simulator", ("Simulation",), "Realistic flying."),
        ("Real-time strategy", ("Strategy",), "Strategy played continuously rather than in turns."),
        ("Turn-based strategy", ("Strategy",), "Strategy played in turns."),
        ("4X", ("Turn-based strategy",), "Explore, expand, exploit and exterminate across a map."),
        ("Grand strategy", ("Strategy",), "Running a nation across history."),
        ("Tower defense", ("Strategy",), "Build defenses to stop waves of enemies."),
        ("MOBA", ("Strategy", "Action"), "Team battles in an arena to destroy the other base."),
        ("Deck-builder", ("Strategy",), "Build a deck of cards as you play."),
        ("Card game", ("Strategy",), "Games played with collectible or fixed decks of cards."),
        ("Party", ("Rhythm & Music",), "Light multiplayer games for groups."),
        ("Science fiction", (), "Games set in the future, in space, or among aliens and advanced "
         "technology."),
        ("Fantasy", (), "Games set in worlds of magic, myth and monsters."),
    ],
}


# Overarching genres added after the first release, so older catalogs get them too.
ADDED_TOP = {5: [("book", "Adventure"), ("book", "Nonfiction")],
             7: [("tv", name) for name, _, _ in TOP["tv"]]}   # the TV media type

# Words that don't change a genre's meaning when filing it: "African Folk Music" is
# filed like "African Folk", "Rock 'N' Roll" like "Rock and roll".
GENERIC_ENDINGS = {"music", "musics", "musik", "musique", "song", "songs"}
# Words that mean "a later wave of": "Space Rock Revival" goes under Space rock.
REVIVAL_ENDINGS = {"revival", "revivalism"}


def _key(name):
    from .catalog import genre_key
    return genre_key(name)


def top_level(media_type):
    """[(name, description)] for a type's starter overarching genres."""
    return [(name, desc) for name, desc, _ in TOP.get(media_type, [])]


def added_top(version):
    """[(media_type, name, description)] for overarching genres added in that schema version."""
    descs = {(t, name): desc for t, entries in TOP.items() for name, desc, _ in entries}
    return [(t, name, descs[(t, name)]) for t, name in ADDED_TOP.get(version, [])]


def aliases(media_type) -> dict:
    """alias key -> overarching genre key, plus each overarching genre's own key."""
    out = {}
    for name, _, alias_names in TOP.get(media_type, []):
        out[_key(name)] = _key(name)
        for a in alias_names:
            out.setdefault(_key(a), _key(name))
    return out


def hints(media_type) -> dict:
    """subgenre key -> (parent names, description)."""
    return {_key(name): (parents, desc) for name, parents, desc in SUB.get(media_type, [])}
