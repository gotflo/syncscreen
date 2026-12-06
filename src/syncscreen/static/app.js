'use strict';

const I18N = {
  en: {
    skip: 'Skip to content', connecting: 'Connecting', live: 'Live', offline: 'Reconnecting',
    openProgram: 'Live program', controlledBy: 'This PC is being recorded by the control room',
    showThisPc: 'Show this PC in the video', recording: 'Recording', start: 'Start', stop: 'Stop',
    readyToRecord: 'Ready to record', sources: 'Screens in the recording',
    sourcesHint: 'The screen framed in red is the one in the video. Click a screen or press its number to switch.',
    noSources: 'No screen chosen: tick at least one screen below.',
    stations: 'PCs and screens',
    stationsHint: 'Tick the screens to record. During a recording, a ticked box means the screen is being recorded.',
    addTitle: 'Add another PC (optional)', addStep1: 'Install and start SyncScreen on the other PC.',
    addStep2: 'Copy the key file (key.txt) of this PC to the other PC\'s data folder, then restart SyncScreen there.',
    addStep3: 'Enter its IP address below, or search the network.', addressLabel: 'Address of another PC',
    addressPlaceholder: 'IP address of another PC (e.g. 192.168.1.20)', add: 'Add', search: 'Search the network',
    keyFile: 'Key file of this PC:', openKeyFolder: 'Open the key folder',
    sessions: 'Recordings on this PC', noRecording: 'No recording yet', cancel: 'Cancel', confirm: 'Confirm', close: 'Close',
    thisPc: 'this PC', hostTag: 'host', onAir: 'ON AIR', show: 'Show in video', remove: 'Remove', screen: 'Screen',
    sound: 'Sound', sound_screen: 'Screen sound', sound_mic: 'Microphone', soundOf: 'Sound recorded on {name}',
    noSoundDevice_screen: 'No sound output on this PC', noSoundDevice_mic: 'No microphone on this PC',
    soundRecording: 'recording now',
    showAria: 'Screen {n}: show {name}', primary: 'main', clockOffset: 'clock', network: 'network', free: 'GB free',
    frames: 'frames', repeated: 'repeated', status_ready: 'Ready', status_recording: 'Recording', status_error: 'Error',
    status_unreachable: 'Unreachable', status_connecting: 'Connecting', status_key_refused: 'Different key',
    recShort: 'REC', screensOf: 'Screens of {name}',
    notInRecording: 'Not in this recording: tick a screen to record it now.',
    notRecorded: 'Not recorded', lastScreenHint: 'Last recorded screen. To end the recording, press Stop.',
    lostScreens: 'Recording lost: {screens}. It resumes automatically when the PC answers.',
    keyRefusedHelp: 'This PC and {name} do not have the same key. Copy the key file below to the data folder of {name}, then restart SyncScreen there.',
    keyFoundHelp: 'Different key: copy key.txt of this PC to {name}, then restart SyncScreen there.',
    controlledMessage: 'Recording driven by the control room {who}',
    controllerSummary: '{name} records this PC: {screens}.', controllerSummaryNone: '{name} records this PC.',
    controllerSince: 'For {time}.', controllerSilent: '{name} has not answered for {n} s. You can stop the recording of this PC.',
    stopThisPc: 'Stop the recording of this PC', confirmStopThisPc: 'Stop the recording of this PC?',
    thisPcStopped: 'Recording of this PC stopped',
    orphans: 'A PC is still recording without a session: the red button stops it',
    confirmStop: 'Stop the recording on every PC?', started: 'Recording started', stopped: 'Recording stopped, assembling the video',
    added: 'PC added', searching: 'Searching', nothingFound: 'No other PC found. Enter its IP address.',
    addFound: 'Add {name} ({address})', keyDifferent: 'Different key',
    shownNow: 'This PC is now in the video', onAirToast: 'On air: {name}',
    finalReady: 'Final video ready', finalVideo: 'Final video', sourceFiles: 'Source files ({n})', folder: 'Folder', delete: 'Delete',
    confirmDelete: 'Delete {name} and all its videos for good?', deleted: 'Recording deleted',
    stationVideos: 'Videos of this PC', interrupted: 'Interrupted session: not assembled yet',
    recoverSession: 'Assemble the interrupted session', recoverStarted: 'Assembling the interrupted session', startingAll: 'Starting on every PC', probing: 'probing',
    finalOnHost: 'The final videos are on the host {name}: open SyncScreen on that PC to see them.', openHostPage: 'Open the host page',
    state_starting: 'Starting recordings', state_recording: 'Recording', state_stopping: 'Stopping recordings',
    state_downloading: 'Fetching videos', state_assembling: 'Assembling the final video', state_done: 'Video ready: final.mp4',
    state_failed: 'The final video could not be made', keyHint: 'Shortcut: press a screen number to switch',
    startWithoutTitle: 'Start without {names}?', startWithoutOneDetail: '{names} cannot record right now.',
    startWithoutManyDetail: '{names} cannot record right now.', startWithoutOne: 'Start without it',
    startWithoutMany: 'Start without them',
    duration: 'Duration', switchList: 'Switches',
    marker: 'Marker', markerAdded: 'Marker added', screenAdded: '{name} is recorded', screenRemoved: '{name} is no longer recorded',
    quality: 'Quality', quality_native: 'Native (up to 4K)', quality_1080p: '1080p (lighter PC)',
    quality_max: 'Max 4:4:4 (sharp colored text, play with VLC)',
    quality_max_hint: 'Max keeps the color of every pixel: colored text and instruments stay sharp. Files are 6 to 22 % larger. The Windows player cannot play them: use VLC or mpv.',
    cursor: 'Mouse pointer', cursor_shown: 'Shown', cursor_hidden: 'Hidden',
    cursor_hidden_hint: 'The mouse pointer will not appear in your next recordings. Show it for a tutorial or a user study.',
    director: 'Automatic director', director_off: 'Off', director_suggest: 'Suggest', director_auto: 'Automatic',
    accept: 'Accept', suggestion: 'Suggestion: show {name}',
    makeHost: 'Make host', makeHostAria: 'Make {name} the host', removeAria: 'Remove {name}',
    confirmRemove: 'Remove {name} from the list of PCs?', removed: '{name} removed',
    confirmHost: 'Make {name} the host? It will drive the recordings of every PC.',
    hostIsThis: 'This PC is the host: it drives the recordings of every PC.',
    hostIsOther: 'This PC is managed by the host {name}. Recordings, PCs and the final video are handled there.',
    hostUnreachable: 'The host {name} cannot be reached. You can release it to take control again.',
    lastState: 'Last state received at {time}.',
    releaseHost: 'Release the host', stopBeingHost: 'Stop being the host', hostSet: '{name} is now the host',
    hostReleased: 'No host any more: every PC can drive the recordings', managedBy: 'Managed by {name}', hostBadge: 'Host',
    confirmRelease: 'Release the host? Every PC will then drive its own recordings.',
    assistantTitle: 'Assistant', assistantHint: 'Control the recording in plain language',
    privacyLocal: 'Local model ({model}): nothing leaves this network.',
    privacyOnline: 'Online model: {provider} ({model}). Your messages, the recording state and screen images are sent to it.',
    privacyOnlineText: 'Online model: {provider} ({model}). Your messages and the recording state are sent to it.',
    privacyNone: 'Simple commands only: no model installed.', installHint: 'Install a model',
    localAiNone: 'Local AI not installed. Simple commands already work.',
    localAiChecking: 'Looking for the local AI on this PC',
    localAiInstalling: 'Installing the local AI. You can keep using SyncScreen meanwhile.',
    localAiOn: 'Local AI: {model}, on this PC.',
    localAiInstall: 'Install the local AI ({model}, {size} GB)',
    localAiOther: 'Other size', localAiOption: '{model}, {size} GB', localAiBest: '{model}, {size} GB (best for this PC)',
    localAiManual: 'Install Ollama from {link}, then come back here.',
    localAiNote: 'Ollama keeps the model on this PC, not in SyncScreen. Nothing leaves the PC.',
    localAiStepOllama: 'Installing Ollama', localAiStepModel: 'Downloading the model',
    localAiStepLoad: 'Loading the model (once, up to 2 minutes)',
    localAiProgress: 'Downloading the model: {done} / {total} GB ({pct}%)',
    localAiReady: 'Local AI ready',
    act_get_state: 'read the state', act_start_recording: 'recording started',
    act_stop_recording: 'recording stopped', act_show_source: 'showed {what}',
    act_set_screens: '{name}: screens {list}', act_set_screens_none: '{name}: no screen',
    act_add_marker: 'marker: {label}', act_add_station: 'added {name}', act_remove_station: 'removed {name}',
    act_run_sync_test: 'synchronization test', act_look_at_screen: 'looked at {what}',
    act_look_blind: 'could not look at {what}', act_schedule_recording: 'planned {name}',
    act_list_schedules: 'read the schedule', act_cancel_schedule: 'cancelled {name}', act_failed: 'action not done',
    localAiErrNoInstaller: 'Ollama cannot be installed from here. Install it from ollama.com, then try again.',
    localAiErrInstall: 'Ollama could not be installed.',
    localAiErrStart: 'Ollama is installed but does not answer. Start it, then try again.',
    localAiErrAnswer: 'Ollama stopped answering during the download.',
    localAiErrModel: 'The model {model} was not installed.',
    localAiErrBusy: 'An installation is already running.',
    localAiErrOther: 'The installation failed.',
    assistantLabel: 'Message to the assistant', assistantPlaceholder: 'e.g. start recording and show PC 2',
    send: 'Send', newChat: 'New chat', dictate: 'Dictate', listening: 'Listening: click again to send', thinking: 'Thinking',
    yes: 'Yes', no: 'No', noSpeech: 'Nothing heard.', micDenied: 'Microphone refused.',
    syncTest: 'Test sync', flashPage: 'Flash page',
    syncTestStarted: 'Synchronization test: 5 flashes. For real screens, open the flash page full screen on each PC.',
    syncReport: 'Sync report', exportFor: 'Edit list for video editors (Resolve, Premiere, Final Cut)',
    scheduleTitle: 'Scheduled recordings', scheduleName: 'Name', scheduleStart: 'Start', scheduleDuration: 'Duration (minutes)',
    scheduleRepeat: 'Repeat', scheduleDays: 'Days', repeat_once: 'Once', repeat_day: 'Every day', repeat_week: 'Some days of the week',
    scheduleScreens: 'The screens ticked below are the ones recorded.', scheduleAdd: 'Schedule', scheduleNone: 'Nothing scheduled',
    scheduleNext: 'next: {when}', scheduled: 'Recording scheduled', unscheduled: 'Schedule removed', running: 'recording',
    enabled: 'On', minutes: '{n} min', days: 'Mon,Tue,Wed,Thu,Fri,Sat,Sun', everyDay: 'every day',
    scheduledNow: 'Scheduled recording "{name}" until {end}',
    status_done: 'done', status_stopped_early: 'stopped early', status_skipped: 'skipped', status_missed: 'missed',
    status_failed: 'failed', status_interrupted: 'interrupted', confirmUnschedule: 'Remove the schedule "{name}"?',
    screenOne: 'screen {n}', screenMany: 'screens {list}', and: 'and', noAnswer: 'No answer',
    notice_screen_gone: 'A screen of {name} is gone: its main screen is chosen instead.',
    notice_low_disk: 'Low disk space on {name}: {gb} GB left.',
    notice_sync_test: 'Sync test: {count} flashes sent, measured after the recording.',
    notice_stop_failed: 'Could not stop {names}: it may still be recording.',
    notice_stopped_without_assembly: 'Recordings stopped on {names}, without assembly.',
    notice_host_released_locally: 'The host was released on this PC only: it could not be told.',
    notice_host_not_known: 'Host set, but {names} does not know it yet: told as soon as it answers.',
    notice_host_some_missing: 'Host set, but some PCs could not be added.',
    notice_station_lost: '{name} stopped answering during the recording. Another screen is shown.',
    notice_station_restarted: '{name} lost its recording. It joins again automatically.',
    notice_station_back: '{name} is back in the recording.',
    notice_mic_missing: 'Microphone not recorded on {name}: no microphone found.',
    notice_screen_sound_missing: 'Screen sound not recorded on {name}: no sound output found.',
    notice_rejoin_failed: '{name} could not join the recording again. Tick its screens to try again.',
    notice_session_recovered: 'Interrupted session {session} assembled.',
    notice_host_back: 'The former host {name} is back. To give it control again, designate it from its card.',
    err_last_screen: 'At least one screen must stay recorded. To end the recording, press Stop.',
    err_screen_not_recorded: '{label} is not recorded right now.',
    err_screen_not_recorded_short: 'This screen is not recorded right now.',
    err_unknown_screen: 'Screen {monitor} does not exist on {name}.', err_unknown_screen_short: 'Unknown screen.',
    err_unreachable: '{name} cannot be reached.', err_unreachable_short: 'No answer.',
    err_key_refused: '{name} has a different key. Copy key.txt of this PC to {name}, then restart SyncScreen there.',
    err_key_refused_short: 'Key refused: the key file must be the same on every PC.',
    err_host_unreachable: 'The host {name} cannot be reached.',
    err_managed_by_host: '{name} is managed by the host {host}: act from there.',
    err_managed_by_host_short: 'This PC is managed by the host {host}.',
    err_is_host: '{name} is the host: start recordings from its page.',
    err_no_recording_here: 'No recording of this session on {name}.',
    err_no_recording_here_short: 'No recording of this session here.',
    err_session_running: 'A recording is already running.', err_no_session: 'No recording is running.',
    err_wait_final: 'Wait until the final video is ready.',
    err_ffmpeg_missing: 'ffmpeg is missing on {name}.', err_ffmpeg_missing_short: 'ffmpeg is missing.',
    err_version_mismatch: '{name} runs another version of SyncScreen ({version}). Install the same version on every PC.',
    err_version_mismatch_short: '{name} runs another version of SyncScreen. Install the same version on every PC.',
    err_busy: '{names} is already recording: stop it first.', err_no_screen: 'Choose at least one screen to record.',
    err_stations_unavailable: 'Could not start on {names}.',
    err_host_released: '{name} released the host {host}: designate it again from this PC.',
    err_assistant_unavailable: 'The model cannot answer. Simple commands still work.',
    err_timeout: 'No answer in time. Try again.', err_network: 'SyncScreen does not answer on this PC.',
  },
  fr: {
    skip: 'Aller au contenu', connecting: 'Connexion', live: 'En direct', offline: 'Reconnexion',
    openProgram: 'Programme en direct', controlledBy: 'Ce PC est enregistré par la régie',
    showThisPc: 'Montrer ce PC dans la vidéo', recording: 'Enregistrement', start: 'Démarrer', stop: 'Arrêter',
    readyToRecord: 'Prêt à enregistrer', sources: 'Écrans de l\'enregistrement',
    sourcesHint: 'L\'écran encadré en rouge est celui montré dans la vidéo. Clique sur un écran ou tape son numéro pour basculer.',
    noSources: 'Aucun écran choisi : coche au moins un écran ci-dessous.',
    stations: 'PC et écrans',
    stationsHint: 'Coche les écrans à enregistrer. Pendant un enregistrement, une case cochée veut dire que l\'écran est enregistré.',
    addTitle: 'Ajouter un autre PC (facultatif)', addStep1: 'Installe et lance SyncScreen sur l\'autre PC.',
    addStep2: 'Copie le fichier de clé (key.txt) de ce PC dans le dossier de données de l\'autre PC, puis relance SyncScreen sur l\'autre PC.',
    addStep3: 'Saisis son adresse IP ci-dessous, ou cherche sur le réseau.', addressLabel: 'Adresse d\'un autre PC',
    addressPlaceholder: 'Adresse IP d\'un autre PC (ex. 192.168.1.20)', add: 'Ajouter', search: 'Chercher sur le réseau',
    keyFile: 'Fichier de clé de ce PC :', openKeyFolder: 'Ouvrir le dossier de la clé',
    sessions: 'Enregistrements de ce PC', noRecording: 'Aucun enregistrement', cancel: 'Annuler', confirm: 'Confirmer', close: 'Fermer',
    thisPc: 'ce PC', hostTag: 'hôte', onAir: 'À L\'ANTENNE', show: 'Montrer', remove: 'Retirer', screen: 'Écran',
    sound: 'Son', sound_screen: 'Son de l\'écran', sound_mic: 'Micro', soundOf: 'Son enregistré sur {name}',
    noSoundDevice_screen: 'Pas de sortie son sur ce PC', noSoundDevice_mic: 'Pas de micro sur ce PC',
    soundRecording: 'en cours d\'enregistrement',
    showAria: 'Écran {n} : montrer {name}', primary: 'principal', clockOffset: 'horloge', network: 'réseau', free: 'Go libres',
    frames: 'images', repeated: 'répétées', status_ready: 'Prêt', status_recording: 'En cours', status_error: 'Erreur',
    status_unreachable: 'Injoignable', status_connecting: 'Connexion', status_key_refused: 'Clé différente',
    recShort: 'REC', screensOf: 'Écrans de {name}',
    notInRecording: 'Hors de cet enregistrement : coche un écran pour l\'enregistrer tout de suite.',
    notRecorded: 'Non enregistré', lastScreenHint: 'Dernier écran enregistré. Pour tout arrêter, utilise Arrêter.',
    lostScreens: 'Enregistrement perdu : {screens}. Il reprendra tout seul quand le PC répondra.',
    keyRefusedHelp: 'Ce PC et {name} n\'ont pas la même clé. Copie le fichier de clé ci-dessous dans le dossier de données de {name}, puis relance SyncScreen sur {name}.',
    keyFoundHelp: 'Clé différente : copie le fichier key.txt de ce PC sur {name}, puis relance SyncScreen sur {name}.',
    controlledMessage: 'Enregistrement piloté par la régie {who}',
    controllerSummary: '{name} enregistre ce PC : {screens}.', controllerSummaryNone: '{name} enregistre ce PC.',
    controllerSince: 'Depuis {time}.', controllerSilent: '{name} ne répond plus depuis {n} s. Tu peux arrêter l\'enregistrement de ce PC.',
    stopThisPc: 'Arrêter l\'enregistrement de ce PC', confirmStopThisPc: 'Arrêter l\'enregistrement de ce PC ?',
    thisPcStopped: 'Enregistrement de ce PC arrêté',
    orphans: 'Un PC enregistre encore sans session : le bouton rouge l\'arrête',
    confirmStop: 'Arrêter l\'enregistrement sur tous les PC ?', started: 'Enregistrement démarré',
    stopped: 'Enregistrement arrêté, assemblage de la vidéo', added: 'PC ajouté', searching: 'Recherche',
    nothingFound: 'Aucun autre PC trouvé. Saisis son adresse IP.', addFound: 'Ajouter {name} ({address})',
    keyDifferent: 'Clé différente',
    shownNow: 'Ce PC est maintenant dans la vidéo', onAirToast: 'À l\'antenne : {name}',
    finalReady: 'Vidéo finale prête', finalVideo: 'Vidéo finale', sourceFiles: 'Fichiers sources ({n})', folder: 'Dossier',
    delete: 'Supprimer', confirmDelete: 'Supprimer définitivement {name} et toutes ses vidéos ?', deleted: 'Enregistrement supprimé',
    stationVideos: 'Vidéos de ce PC', interrupted: 'Séance interrompue : pas encore assemblée',
    recoverSession: 'Assembler la séance interrompue', recoverStarted: 'Assemblage de la séance interrompue', startingAll: 'Démarrage sur tous les PC', probing: 'détection',
    finalOnHost: 'Les vidéos finales sont sur l\'hôte {name} : ouvre SyncScreen sur ce PC pour les voir.', openHostPage: 'Ouvrir la page de l\'hôte',
    state_starting: 'Démarrage des enregistrements', state_recording: 'Enregistrement en cours',
    state_stopping: 'Arrêt des enregistrements', state_downloading: 'Récupération des vidéos',
    state_assembling: 'Assemblage de la vidéo finale', state_done: 'Vidéo prête : final.mp4',
    state_failed: 'La vidéo finale n\'a pas pu être faite', keyHint: 'Raccourci : tape le numéro d\'un écran pour basculer',
    startWithoutTitle: 'Démarrer sans {names} ?', startWithoutOneDetail: '{names} ne peut pas enregistrer pour le moment.',
    startWithoutManyDetail: '{names} ne peuvent pas enregistrer pour le moment.', startWithoutOne: 'Démarrer sans lui',
    startWithoutMany: 'Démarrer sans eux',
    duration: 'Durée', switchList: 'Bascules',
    marker: 'Marqueur', markerAdded: 'Marqueur ajouté', screenAdded: '{name} est enregistré', screenRemoved: '{name} n\'est plus enregistré',
    quality: 'Qualité', quality_native: 'Native (jusqu\'à 4K)', quality_1080p: '1080p (PC plus léger)',
    quality_max: 'Max 4:4:4 (texte coloré net, lire avec VLC)',
    quality_max_hint: 'Max garde la couleur de chaque pixel : le texte coloré et les instruments restent nets. Les fichiers sont 6 à 22 % plus lourds. Le lecteur de Windows ne les lit pas : utilise VLC ou mpv.',
    cursor: 'Pointeur de la souris', cursor_shown: 'Affiché', cursor_hidden: 'Caché',
    cursor_hidden_hint: 'Le pointeur de la souris n\'apparaîtra pas dans tes prochains enregistrements. Affiche-le pour un tutoriel ou une étude d\'utilisateurs.',
    director: 'Réalisateur automatique', director_off: 'Arrêté', director_suggest: 'Suggestions', director_auto: 'Automatique',
    accept: 'Accepter', suggestion: 'Suggestion : montrer {name}',
    makeHost: 'Désigner hôte', makeHostAria: 'Désigner {name} comme hôte', removeAria: 'Retirer {name}',
    confirmRemove: 'Retirer {name} de la liste des PC ?', removed: '{name} retiré',
    confirmHost: 'Faire de {name} l\'hôte ? Il pilotera les enregistrements de tous les PC.',
    hostIsThis: 'Ce PC est l\'hôte : il pilote les enregistrements de tous les PC.',
    hostIsOther: 'Ce PC est géré par l\'hôte {name}. Les enregistrements, les PC et la vidéo finale sont gérés par lui.',
    hostUnreachable: 'L\'hôte {name} est injoignable. Tu peux le libérer pour reprendre la main.',
    lastState: 'Dernier état reçu à {time}.',
    releaseHost: 'Libérer l\'hôte', stopBeingHost: 'Ne plus être l\'hôte', hostSet: '{name} est maintenant l\'hôte',
    hostReleased: 'Plus d\'hôte : chaque PC peut piloter les enregistrements', managedBy: 'Géré par {name}', hostBadge: 'Hôte',
    confirmRelease: 'Libérer l\'hôte ? Chaque PC pilotera alors ses propres enregistrements.',
    assistantTitle: 'Assistant', assistantHint: 'Piloter l\'enregistrement en langage courant',
    privacyLocal: 'Modèle local ({model}) : rien ne sort de ce réseau.',
    privacyOnline: 'Modèle en ligne : {provider} ({model}). Tes messages, l\'état de l\'enregistrement et les images d\'écran lui sont envoyés.',
    privacyOnlineText: 'Modèle en ligne : {provider} ({model}). Tes messages et l\'état de l\'enregistrement lui sont envoyés.',
    privacyNone: 'Commandes simples seulement : aucun modèle installé.', installHint: 'Installer un modèle',
    localAiNone: 'IA locale non installée. Les commandes simples marchent déjà.',
    localAiChecking: 'Recherche de l\'IA locale sur ce PC',
    localAiInstalling: 'Installation de l\'IA locale. Tu peux continuer à utiliser SyncScreen pendant ce temps.',
    localAiOn: 'IA locale : {model}, sur ce PC.',
    localAiInstall: 'Installer l\'IA locale ({model}, {size} Go)',
    localAiOther: 'Autre taille', localAiOption: '{model}, {size} Go', localAiBest: '{model}, {size} Go (conseillé pour ce PC)',
    localAiManual: 'Installe Ollama depuis {link}, puis reviens ici.',
    localAiNote: 'Le modèle est gardé par Ollama sur ce PC, pas dans SyncScreen. Rien ne sort du PC.',
    localAiStepOllama: 'Installation d\'Ollama', localAiStepModel: 'Téléchargement du modèle',
    localAiStepLoad: 'Chargement du modèle (une seule fois, jusqu\'à 2 minutes)',
    localAiProgress: 'Téléchargement du modèle : {done} / {total} Go ({pct} %)',
    localAiReady: 'IA locale prête',
    act_get_state: 'état lu', act_start_recording: 'enregistrement démarré',
    act_stop_recording: 'enregistrement arrêté', act_show_source: '{what} affiché',
    act_set_screens: '{name} : écrans {list}', act_set_screens_none: '{name} : aucun écran',
    act_add_marker: 'marqueur : {label}', act_add_station: '{name} ajouté', act_remove_station: '{name} retiré',
    act_run_sync_test: 'test de synchro', act_look_at_screen: '{what} regardé',
    act_look_blind: 'impossible de regarder {what}', act_schedule_recording: '{name} programmé',
    act_list_schedules: 'programme lu', act_cancel_schedule: '{name} annulé', act_failed: 'action impossible',
    localAiErrNoInstaller: 'Ollama ne peut pas être installé d\'ici. Installe-le depuis ollama.com, puis réessaie.',
    localAiErrInstall: 'Ollama n\'a pas pu être installé.',
    localAiErrStart: 'Ollama est installé mais ne répond pas. Lance-le, puis réessaie.',
    localAiErrAnswer: 'Ollama a cessé de répondre pendant le téléchargement.',
    localAiErrModel: 'Le modèle {model} n\'a pas été installé.',
    localAiErrBusy: 'Une installation est déjà en cours.',
    localAiErrOther: 'L\'installation a échoué.',
    assistantLabel: 'Message à l\'assistant', assistantPlaceholder: 'ex. démarre l\'enregistrement et montre le PC 2',
    send: 'Envoyer', newChat: 'Nouvelle discussion', dictate: 'Dicter', listening: 'Écoute en cours : clique encore pour envoyer',
    thinking: 'Réflexion en cours', yes: 'Oui', no: 'Non', noSpeech: 'Rien entendu.', micDenied: 'Micro refusé.',
    syncTest: 'Tester la synchro', flashPage: 'Page de flash',
    syncTestStarted: 'Test de synchronisation : 5 flashs. Pour de vrais écrans, ouvre la page de flash en plein écran sur chaque PC.',
    syncReport: 'Rapport de synchro', exportFor: 'Montage pour logiciels vidéo (Resolve, Premiere, Final Cut)',
    scheduleTitle: 'Enregistrements programmés', scheduleName: 'Nom', scheduleStart: 'Début', scheduleDuration: 'Durée (minutes)',
    scheduleRepeat: 'Répétition', scheduleDays: 'Jours', repeat_once: 'Une fois', repeat_day: 'Tous les jours',
    repeat_week: 'Certains jours de la semaine', scheduleScreens: 'Les écrans cochés plus bas sont ceux enregistrés.',
    scheduleAdd: 'Programmer', scheduleNone: 'Rien de programmé', scheduleNext: 'prochain : {when}',
    scheduled: 'Enregistrement programmé', unscheduled: 'Programmation supprimée', running: 'en cours',
    enabled: 'Actif', minutes: '{n} min', days: 'lun,mar,mer,jeu,ven,sam,dim', everyDay: 'tous les jours',
    scheduledNow: 'Enregistrement programmé « {name} » jusqu\'à {end}',
    status_done: 'fait', status_stopped_early: 'arrêté avant la fin', status_skipped: 'sauté', status_missed: 'manqué',
    status_failed: 'échec', status_interrupted: 'interrompu', confirmUnschedule: 'Supprimer la programmation « {name} » ?',
    screenOne: 'écran {n}', screenMany: 'écrans {list}', and: 'et', noAnswer: 'Pas de réponse',
    notice_screen_gone: 'Un écran de {name} a disparu : son écran principal est choisi à la place.',
    notice_low_disk: 'Peu de place sur le disque de {name} : il reste {gb} Go.',
    notice_sync_test: 'Test de synchro : {count} flashs envoyés, mesurés après l\'enregistrement.',
    notice_stop_failed: 'Impossible d\'arrêter {names} : il enregistre peut-être encore.',
    notice_stopped_without_assembly: 'Enregistrements arrêtés sur {names}, sans assemblage.',
    notice_host_released_locally: 'L\'hôte est libéré sur ce PC seulement : il n\'a pas pu être prévenu.',
    notice_host_not_known: 'Hôte désigné, mais {names} ne le sait pas encore : il sera prévenu dès qu\'il répondra.',
    notice_host_some_missing: 'Hôte désigné, mais certains PC n\'ont pas pu être ajoutés.',
    notice_station_lost: '{name} ne répond plus pendant l\'enregistrement. Un autre écran est montré.',
    notice_station_restarted: '{name} a perdu son enregistrement. Il le reprend tout seul.',
    notice_station_back: '{name} est de retour dans l\'enregistrement.',
    notice_mic_missing: 'Micro non enregistré sur {name} : aucun micro trouvé.',
    notice_screen_sound_missing: 'Son de l\'écran non enregistré sur {name} : aucune sortie son trouvée.',
    notice_rejoin_failed: '{name} n\'a pas pu reprendre l\'enregistrement. Coche ses écrans pour réessayer.',
    notice_session_recovered: 'Séance interrompue {session} assemblée.',
    notice_host_back: 'L\'ancien hôte {name} est de retour. Pour lui rendre la main, désigne-le depuis sa carte.',
    err_last_screen: 'Au moins un écran doit rester enregistré. Pour tout arrêter, utilise Arrêter.',
    err_screen_not_recorded: '{label} n\'est pas enregistré en ce moment.',
    err_screen_not_recorded_short: 'Cet écran n\'est pas enregistré en ce moment.',
    err_unknown_screen: 'L\'écran {monitor} n\'existe pas sur {name}.', err_unknown_screen_short: 'Écran inconnu.',
    err_unreachable: '{name} est injoignable.', err_unreachable_short: 'Pas de réponse.',
    err_key_refused: '{name} a une clé différente. Copie le fichier key.txt de ce PC sur {name}, puis relance SyncScreen sur {name}.',
    err_key_refused_short: 'Clé refusée : le fichier key.txt doit être le même sur chaque PC.',
    err_host_unreachable: 'L\'hôte {name} est injoignable.',
    err_managed_by_host: '{name} est géré par l\'hôte {host} : agis depuis l\'hôte.',
    err_managed_by_host_short: 'Ce PC est géré par l\'hôte {host}.',
    err_is_host: '{name} est l\'hôte : lance les enregistrements depuis sa page.',
    err_no_recording_here: 'Aucun enregistrement de cette session sur {name}.',
    err_no_recording_here_short: 'Aucun enregistrement de cette session ici.',
    err_session_running: 'Un enregistrement est déjà en cours.', err_no_session: 'Aucun enregistrement en cours.',
    err_wait_final: 'Attends que la vidéo finale soit prête.',
    err_ffmpeg_missing: 'ffmpeg est introuvable sur {name}.', err_ffmpeg_missing_short: 'ffmpeg est introuvable.',
    err_version_mismatch: '{name} a une autre version de SyncScreen ({version}). Installe la même version sur chaque PC.',
    err_version_mismatch_short: '{name} a une autre version de SyncScreen. Installe la même version sur chaque PC.',
    err_busy: '{names} enregistre déjà : arrête-le d\'abord.', err_no_screen: 'Choisis au moins un écran à enregistrer.',
    err_stations_unavailable: 'Impossible de démarrer sur {names}.',
    err_host_released: '{name} a libéré l\'hôte {host} : désigne-le de nouveau depuis ce PC.',
    err_assistant_unavailable: 'Le modèle ne peut pas répondre. Les commandes simples marchent toujours.',
    err_timeout: 'Pas de réponse à temps. Réessaie.', err_network: 'SyncScreen ne répond pas sur ce PC.',
  },
};

// Messages of the schedule history, written in English by the server.
const HISTORY_FR = [
  [/Recorded until the planned end/g, 'Enregistré jusqu\'à la fin prévue'],
  [/Stopped before the planned end \(by hand or after an error\); left as is/g, 'Arrêté avant la fin prévue (à la main ou après une erreur)'],
  [/The application was closed during this recording/g, 'L\'application a été fermée pendant cet enregistrement'],
  [/The recording did not start in time/g, 'L\'enregistrement n\'a pas démarré à temps'],
  [/This one-time recording was disabled/g, 'Cet enregistrement unique était désactivé'],
  [/A session is already running/g, 'Un enregistrement était déjà en cours'],
  [/The previous recording was still being finished until the end of this slot/g, 'L\'enregistrement précédent se terminait encore jusqu\'à la fin de ce créneau'],
  [/Start missed by more than (\d+) s \(PC off or asleep, or application closed\)/g, 'Départ manqué de plus de $1 s (PC éteint ou en veille, ou application fermée)'],
  [/: (\d+) starts missed, the last on ([\d-]+ [\d:]+)/g, ' : $1 départs manqués, le dernier le $2'],
  [/Recorded without (.+?) \(unreachable\)/g, 'Enregistré sans $1 (injoignable)'],
  [/Screens of (.+?) not changed: /g, 'Écrans de $1 non changés : '],
  [/Could not start, even without (.+?): /g, 'Démarrage impossible, même sans $1 : '],
  [/Could not start: /g, 'Démarrage impossible : '],
  [/Could not stop the recording '(.+?)': /g, 'Impossible d\'arrêter l\'enregistrement « $1 » : '],
  [/\. Stop it by hand/g, '. Arrête-le à la main'],
  [/The control room did not answer in time; the session is followed if it starts/g, 'La régie n\'a pas répondu à temps ; la session sera suivie si elle démarre'],
  [/Could not read the control room: /g, 'Impossible de lire l\'état de la régie : '],
  [/the start did not answer within (\d+) s/g, 'le démarrage n\'a pas répondu en $1 s'],
];

const ACTIVE = ['starting', 'recording', 'stopping', 'downloading', 'assembling'];
const BUSY = ['starting', 'stopping', 'downloading', 'assembling'];
const OFFLINE = ['unreachable', 'key_refused'];
// Raw system errors ("[WinError 10061]", "urlopen error") are never shown as is.
const RAW_ERROR = /WinError|Errno|urlopen|Connection(Refused|Reset|Aborted)Error|timed out|Max retries|RemoteDisconnected|HTTPConnectionPool/i;

let lang = localStorage.getItem('syncscreen.lang') || ((navigator.language || 'en').toLowerCase().startsWith('fr') ? 'fr' : 'en');
let state = null;
let linkOpen = false;
let lastEventAt = 0;
let lastFreshAt = 0;
let lastLinkUp = null;
let lastSession = null;
let localSwitch = null;
let recordBusy = false;
let recordVisible = true;
let switchesKey = '';
let historyKey = '';
let dismissedNotice = sessionStorage.getItem('syncscreen.notice') || '';
const tiles = new Map();
const stationCards = new Map();
const scheduleRows = new Map();
const pending = new Set();
const $ = (id) => document.getElementById(id);

// --- small helpers ---------------------------------------------------------------

function t(key, vars = {}) {
  const text = (I18N[lang] && I18N[lang][key]) || I18N.en[key] || key;
  return text.replace(/\{(\w+)\}/g, (_, name) => String(vars[name] ?? ''));
}

// A number written the French way (decimal comma) on the French page.
function decimal(value) {
  return lang === 'fr' ? String(value).replace('.', ',') : String(value);
}

function joinList(items) {
  const list = items.map(String);
  if (list.length <= 1) return list.join('');
  return `${list.slice(0, -1).join(', ')} ${t('and')} ${list[list.length - 1]}`;
}

function screensText(numbers) {
  return numbers.length === 1 ? t('screenOne', { n: numbers[0] }) : t('screenMany', { list: joinList(numbers) });
}

function setText(el, text) {
  const value = String(text ?? '');
  if (el.textContent !== value) el.textContent = value;
}

function setAttr(el, name, value) {
  if (el.getAttribute(name) !== value) el.setAttribute(name, value);
}

// Move a node only when it is not already at its place: moving a node
// drops the keyboard focus inside it.
function placeChild(zone, node, index) {
  if (zone.children[index] !== node) zone.insertBefore(node, zone.children[index] || null);
}

function isLocalPage() {
  return ['localhost', '127.0.0.1', '[::1]', '::1'].includes(location.hostname);
}

const pad = (n) => String(n).padStart(2, '0');
function clockText(seconds) {
  const s = Math.max(0, Math.floor(seconds || 0));
  return `${pad(Math.floor(s / 3600))}:${pad(Math.floor((s % 3600) / 60))}:${pad(s % 60)}`;
}
function timeOfDay(ms) {
  const d = new Date(ms);
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}
function gb(bytes) { return bytes == null ? '' : `${(bytes / 1073741824).toFixed(0)} ${t('free')}`; }
function size(bytes) {
  if (bytes < 1048576) return `${(bytes / 1024).toFixed(0)} ${lang === 'fr' ? 'Ko' : 'KB'}`;
  return `${decimal((bytes / 1048576).toFixed(1))} ${lang === 'fr' ? 'Mo' : 'MB'}`;
}
function stationPath(id) { return `/api/control/stations/${encodeURIComponent(id)}`; }

function friendly(text) {
  if (!text) return '';
  return RAW_ERROR.test(String(text)) ? t('noAnswer') : String(text);
}

// A server message with a code: translated when the code and its parameters
// are known, otherwise its English text.
function coded(prefix, code, params, fallback) {
  const key = `${prefix}_${code}`;
  if (code && key in I18N.en) {
    const vars = {};
    Object.entries(params || {}).forEach(([k, v]) => {
      vars[k] = Array.isArray(v) ? joinList(v) : v;
      if (lang === 'fr' && k === 'gb') vars[k] = String(v).replace('.', ',');
    });
    for (const candidate of [key, `${key}_short`]) {
      if (!(candidate in I18N.en)) continue;
      const needed = [...I18N.en[candidate].matchAll(/\{(\w+)\}/g)].map((m) => m[1]);
      if (needed.every((n) => vars[n] != null && vars[n] !== '')) return t(candidate, vars);
    }
  }
  return friendly(fallback);
}

function errorText(err) {
  if (!err) return '';
  if (err.code === 'timeout' || err.code === 'network') return t(`err_${err.code}`);
  return coded('err', err.code, err.params, err.message);
}

function historyText(text) {
  if (!text || lang !== 'fr') return friendly(text);
  return friendly(HISTORY_FR.reduce((out, [pattern, replacement]) => out.replace(pattern, replacement), String(text)));
}

// --- state ---------------------------------------------------------------------------

function stationOf(id) { return (state && state.stations.find((s) => s.id === id)) || null; }
function managedByHost() { return Boolean(state && state.host && !state.host.self); }
function hostDown() { return managedByHost() && state.host.reachable === false; }
// Another control room records this PC, without a designated host (with a
// host, every page drives the host).
function controlledHere() { return Boolean(state && state.controlled_by) && !managedByHost(); }
function controllerSilent() { return controlledHere() && Boolean(state.controller && state.controller.silent); }
// The page is read-only while that control room answers. Once it is silent,
// the red button stops every recording it left behind.
function readOnly() { return controlledHere() && !controllerSilent(); }
function showControllerSummary() { return controlledHere() && Boolean(state.controller); }
function sessionLive() { return Boolean(state && state.session && state.session.state === 'recording'); }
function sessionActive() { return Boolean(state && state.session && ACTIVE.includes(state.session.state)); }
function linkUp() { return linkOpen && Date.now() - lastEventAt < 9000; }
function isStale() { return Boolean(state) && (!linkUp() || hostDown()); }
function screenLabel(s, m) { return s.monitors.length > 1 ? `${s.name} · ${t('screen')} ${m}` : s.name; }
function sourceLabel(id) {
  if (!id || !state) return id || '';
  const src = state.sources.find((x) => x.id === id);
  const cut = id.lastIndexOf('#');
  const station = stationOf(src ? src.station : id.slice(0, cut));
  const monitor = src ? src.monitor : Number(id.slice(cut + 1));
  if (station) return screenLabel(station, monitor);
  return (src && src.label) || id;
}
// Recorded during a session, or chosen before it: the screens that can be put on air.
function switchable(src) { return !(sessionLive() && src.recording === false); }

function applyState(next) {
  if (!next || !Array.isArray(next.stations) || !Array.isArray(next.sources)) return;
  const before = state;
  state = next;
  if (!hostDown()) lastFreshAt = Date.now();
  announceShown(before, next);
  render();
}

// The screen on air can change without the operator (a screen removed, the
// director, another page): say it.
function announceShown(before, next) {
  if (!before || !before.shown || !next.shown || before.shown === next.shown) return;
  const mine = localSwitch && localSwitch.id === next.shown && Date.now() - localSwitch.at < 15000;
  if (mine) localSwitch = null;
  if (!mine || (next.shown_by && next.shown_by !== 'operator')) toast(t('onAirToast', { name: sourceLabel(next.shown) }));
}

// --- network ---------------------------------------------------------------------

async function api(path, data, timeoutMs = 20000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const options = { signal: controller.signal };
  if (data !== undefined) {
    options.method = 'POST';
    options.headers = { 'Content-Type': 'application/json' };
    options.body = JSON.stringify(data);
  }
  try {
    const response = await fetch(path, options);
    const json = await response.json().catch(() => ({}));
    if (!response.ok) {
      const error = new Error(json.error || `HTTP ${response.status}`);
      error.status = response.status;
      error.data = json;
      error.code = json.code || null;
      error.params = json.params || {};
      throw error;
    }
    return json;
  } catch (err) {
    if (err.name === 'AbortError') throw Object.assign(new Error('timeout'), { code: 'timeout' });
    if (err instanceof TypeError) throw Object.assign(new Error('network'), { code: 'network' });
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

function toast(message, isError = false) {
  if (!message) return;
  const zone = $('toasts');
  const el = document.createElement('div');
  el.className = 'toast' + (isError ? ' error' : '');
  el.textContent = message;
  zone.appendChild(el);
  while (zone.children.length > 4) zone.firstElementChild.remove();
  setTimeout(() => el.remove(), isError ? 8000 : 4000);
}
function showError(err) { toast(errorText(err), true); }

function confirmDialog(message, { detail = '', ok = t('confirm'), cancel = t('cancel'), danger = true } = {}) {
  const dialog = $('dialog');
  $('dialogText').textContent = message;
  $('dialogDetail').textContent = detail;
  $('dialogDetail').classList.toggle('hidden', !detail);
  $('dialogOk').textContent = ok;
  $('dialogOk').className = `btn ${danger ? 'danger' : 'primary'}`;
  $('dialogCancel').textContent = cancel;
  return new Promise((resolve) => {
    dialog.addEventListener('close', () => resolve(dialog.returnValue === 'ok'), { once: true });
    dialog.returnValue = '';
    dialog.showModal();
    $('dialogOk').focus();
  });
}

function setLive(mode) {
  const el = $('live');
  el.classList.toggle('on', mode === 'on');
  el.classList.toggle('off', mode === 'off');
  setText($('liveText'), t(mode === 'on' ? 'live' : mode === 'off' ? 'offline' : 'connecting'));
}

function refreshLink() {
  const up = linkUp();
  setLive(up ? 'on' : (lastEventAt ? 'off' : 'connecting'));
  if (up !== lastLinkUp) {
    lastLinkUp = up;
    render();
  }
}

// One event stream per page: the browser shares 6 connections per address
// between all the tabs, so the page never keeps more than one open.
function connectEvents() {
  const source = new EventSource('/api/events');
  source.addEventListener('open', () => { linkOpen = true; });
  source.addEventListener('state', (event) => {
    let next;
    try { next = JSON.parse(event.data); } catch (err) { return; }
    linkOpen = true;
    lastEventAt = Date.now();
    applyState(next);
    refreshLink();
  });
  source.addEventListener('error', () => {
    linkOpen = source.readyState === EventSource.OPEN;
    refreshLink();
  });
  setInterval(refreshLink, 2000);
}

// --- previews: short single-image requests, never long streams -------------------
//
// At most two images are loaded at once, so an action always finds a free
// connection, even with the live program open in another tab. The screen on
// air refreshes about 3 times a second, the others more slowly, and nothing
// is loaded while the tab is hidden.

const PREVIEW = { onAir: 300, other: 1500, idle: 4000, thumb: 5000, inFlight: 2, timeout: 6000 };
const previews = new Set();
let previewsInFlight = 0;

function makePreview(img, url, interval) {
  const job = { img, url, interval, nextAt: 0, startedAt: 0, busy: false, paused: false, failures: 0, objectUrl: null };
  previews.add(job);
  return job;
}

function setPreviewRate(job, interval, paused) {
  job.paused = paused;
  if (job.interval !== interval) {
    job.interval = interval;
    job.nextAt = Math.min(job.nextAt, job.startedAt + interval);
  }
}

function dropPreview(job) {
  previews.delete(job);
  job.paused = true;
  if (job.abort) job.abort.abort();
  if (job.objectUrl) URL.revokeObjectURL(job.objectUrl);
}

function pumpPreviews() {
  if (document.hidden || !state || isStale()) return;
  const now = performance.now();
  const due = [...previews].filter((j) => !j.busy && !j.paused && j.nextAt <= now)
    .sort((a, b) => a.interval - b.interval || a.nextAt - b.nextAt);
  for (const job of due) {
    if (previewsInFlight >= PREVIEW.inFlight) break;
    loadPreview(job);
  }
}

async function loadPreview(job) {
  job.busy = true;
  job.startedAt = performance.now();
  previewsInFlight += 1;
  job.abort = new AbortController();
  const timer = setTimeout(() => job.abort.abort(), PREVIEW.timeout);
  let ok = false;
  try {
    const response = await fetch(job.url(), { signal: job.abort.signal, cache: 'no-store' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const blob = await response.blob();
    if (previews.has(job)) {
      const old = job.objectUrl;
      job.objectUrl = URL.createObjectURL(blob);
      job.img.src = job.objectUrl;
      if (old) URL.revokeObjectURL(old);
      ok = true;
    }
  } catch (err) {
    // A failed image is tried again later, more and more slowly.
  } finally {
    clearTimeout(timer);
    job.abort = null;
    job.busy = false;
    previewsInFlight -= 1;
    job.failures = ok ? 0 : job.failures + 1;
    job.nextAt = ok ? Math.max(performance.now(), job.startedAt + job.interval)
      : performance.now() + Math.min(10000, 1500 * job.failures);
    pumpPreviews();
  }
}

setInterval(pumpPreviews, 100);
document.addEventListener('visibilitychange', pumpPreviews);

// --- screens in the recording (one tile per source) --------------------------------

function buildTile(src) {
  const tile = document.createElement('article');
  tile.className = 'card';
  tile.innerHTML = `
    <button class="screen" type="button"><img alt=""><span class="num"></span><span class="onair"></span>
      <span class="rec"></span><span class="idle-label"></span><span class="meter" aria-hidden="true"><span></span></span></button>
    <div class="body row"><span class="name"></span><span class="small res"></span></div>`;
  const button = tile.querySelector('.screen');
  tile.width = 480;
  tile.preview = makePreview(tile.querySelector('img'),
    () => `${stationPath(src.station)}/preview?monitor=${src.monitor}&width=${tile.width}&t=${Date.now()}`, PREVIEW.other);
  button.addEventListener('click', () => {
    if (button.getAttribute('aria-disabled') === 'true') return;
    switchTo(src.id);
  });
  return tile;
}

function renderSources() {
  const zone = $('sources');
  const list = showControllerSummary() ? [] : state.sources;
  const ids = new Set(list.map((s) => s.id));
  for (const [id, tile] of tiles) {
    if (!ids.has(id)) { dropPreview(tile.preview); tile.remove(); tiles.delete(id); }
  }
  const director = state.director || {};
  const live = sessionLive();
  const stale = isStale();
  const ro = readOnly();
  list.forEach((src, index) => {
    let tile = tiles.get(src.id);
    if (!tile) { tile = buildTile(src); tiles.set(src.id, tile); }
    placeChild(zone, tile, index);
    const station = stationOf(src.station) || { status: 'connecting', monitors: [], name: src.name };
    const shown = src.id === state.shown;
    const idle = !switchable(src);
    const offline = OFFLINE.includes(station.status);
    const lost = (station.lost || []).includes(src.monitor);
    const number = src.number ?? index + 1;
    tile.classList.toggle('shown', shown);
    tile.classList.toggle('rec-on', live && !idle && !lost);
    tile.classList.toggle('idle', idle || offline);
    setText(tile.querySelector('.num'), number);
    setText(tile.querySelector('.onair'), t('onAir'));
    setText(tile.querySelector('.rec'), live && !idle && !lost ? t('recShort') : '');
    setText(tile.querySelector('.idle-label'), offline ? t(`status_${station.status}`) : idle ? t('notRecorded') : '');
    const label = sourceLabel(src.id);
    const name = station.here ? `${label} (${t('thisPc')})` : label;
    setText(tile.querySelector('.name'), name);
    const m = station.monitors.find((x) => x.index === src.monitor);
    setText(tile.querySelector('.res'), m ? `${m.width}×${m.height}` : '');
    const button = tile.querySelector('.screen');
    setAttr(button, 'aria-label', t('showAria', { n: number, name }));
    setAttr(button, 'aria-pressed', String(shown));
    setAttr(button, 'aria-disabled', String(idle || stale || ro));
    setAttr(tile.querySelector('img'), 'alt', name);
    const reading = (director.stations || {})[src.id];
    const meter = tile.querySelector('.meter');
    meter.classList.toggle('hidden', !director.mode || director.mode === 'off' || !reading || reading.score == null);
    if (reading && reading.score != null) meter.firstElementChild.style.width = `${Math.min(100, Math.sqrt(reading.score) * 100).toFixed(0)}%`;
    tile.width = shown ? 640 : 480;
    setPreviewRate(tile.preview, shown ? PREVIEW.onAir : idle ? PREVIEW.idle : PREVIEW.other, OFFLINE.includes(station.status));
  });
  $('noSources').classList.toggle('hidden', list.length > 0 || showControllerSummary());
}

// --- this PC recorded by another one, without a host ---------------------------------

function renderControlled() {
  const here = controlledHere();
  const c = state.controller;
  $('controlledBanner').classList.toggle('hidden', !here);
  const who = (c && c.name) || state.controlled_by || '';
  setText($('controller'), who);
  const silent = controllerSilent();
  $('showThisPc').classList.toggle('hidden', silent);
  $('markHere').classList.toggle('hidden', silent);
  $('controllerSilent').classList.toggle('hidden', !silent);
  if (silent) setText($('controllerSilent'), t('controllerSilent', { name: who, n: c.seen_ago || 0 }));
  $('stopThisPc').classList.toggle('hidden', !silent);
  const summary = showControllerSummary();
  $('controllerSummary').classList.toggle('hidden', !summary);
  $('sources').classList.toggle('hidden', summary);
  $('sourcesHint').classList.toggle('hidden', summary);
  if (summary) {
    const monitors = c.monitors || [];
    setText($('controllerSummaryText'), monitors.length ? t('controllerSummary', { name: who, screens: screensText(monitors) })
      : t('controllerSummaryNone', { name: who }));
  }
  renderControllerSince();
}

// Seconds since another control room started recording this PC, or null.
function controlledSeconds() {
  const c = state && state.controller;
  return showControllerSummary() && c.started ? Date.now() / 1000 - c.started : null;
}

function renderControllerSince() {
  const seconds = controlledSeconds();
  const el = $('controllerSince');
  el.classList.toggle('hidden', seconds == null);
  if (seconds == null) return;
  setText(el, t('controllerSince', { time: clockText(seconds) }));
  setText($('timer'), clockText(seconds));
}

async function stopThisPc() {
  if (!(await confirmDialog(t('confirmStopThisPc'), { ok: t('stop') }))) return;
  try {
    await api('/api/recording/stop', {}, 60000);
    toast(t('thisPcStopped'));
  } catch (err) { showError(err); }
}

// --- PCs and their screens -----------------------------------------------------------

function buildStation(station) {
  const card = document.createElement('article');
  card.className = 'station';
  card.innerHTML = `
    <div class="row"><div class="title"><span class="name"></span> <span class="tag here hidden"></span> <span class="tag host hidden"></span></div><span class="badge"></span></div>
    <div class="small address"></div>
    <div class="picker" role="group"></div>
    <div class="sound-row" role="group"><span class="sound-label"></span>
      <label class="sound-pick"><input type="checkbox" value="screen"><span class="sound-text"></span></label>
      <label class="sound-pick"><input type="checkbox" value="mic"><span class="sound-text"></span></label></div>
    <div class="small note hidden"></div>
    <div class="warn-text lost hidden"></div>
    <div class="key-help hidden"><p class="warn-text"></p><code></code></div>
    <div class="small tech"></div>
    <div class="warn-text problem"></div>
    <div class="actions"><button class="btn small make-host" type="button"></button><button class="btn small remove" type="button"></button></div>`;
  card.querySelector('.remove').addEventListener('click', () => removeStation(station.id));
  card.querySelector('.make-host').addEventListener('click', () => makeHost(station.id));
  card.querySelectorAll('.sound-pick input').forEach((box) => {
    box.addEventListener('click', (event) => { if (box.getAttribute('aria-disabled') === 'true') event.preventDefault(); });
    box.addEventListener('change', () => toggleSound(station.id, card));
  });
  card.thumbs = new Map();
  return card;
}

function buildPick(card, stationId, monitor) {
  const label = document.createElement('label');
  label.className = 'pick';
  label.innerHTML = '<input type="checkbox"><span class="pick-num"></span><span class="thumb"><img alt=""><span class="pick-rec"></span></span><span class="pick-text"></span>';
  const box = label.querySelector('input');
  box.value = monitor;
  // aria-disabled rather than disabled: a disabled box would lose the keyboard focus.
  box.addEventListener('click', (event) => { if (box.getAttribute('aria-disabled') === 'true') event.preventDefault(); });
  box.addEventListener('change', () => toggleScreen(stationId, card));
  label.preview = makePreview(label.querySelector('img'),
    () => `${stationPath(stationId)}/preview?monitor=${monitor}&width=240&t=${Date.now()}`, PREVIEW.thumb);
  return label;
}

function displayStatus(s) {
  if (['unreachable', 'error', 'key_refused', 'connecting'].includes(s.status)) return s.status;
  if (sessionLive() && (s.active || []).length) return 'recording';
  return s.status;
}

function renderStations() {
  const zone = $('stations');
  const ids = new Set(state.stations.map((s) => s.id));
  for (const [id, card] of stationCards) {
    if (!ids.has(id)) {
      card.thumbs.forEach((pick) => dropPreview(pick.preview));
      card.remove();
      stationCards.delete(id);
    }
  }
  const live = sessionLive();
  const active = sessionActive();
  const stale = isStale();
  const ro = readOnly();
  const recordedScreens = live ? state.stations.reduce((n, s) => n + (s.active || []).filter((m) => !(s.lost || []).includes(m)).length, 0) : 0;
  state.stations.forEach((s, index) => {
    let card = stationCards.get(s.id);
    if (!card) { card = buildStation(s); stationCards.set(s.id, card); }
    placeChild(zone, card, index);
    setText(card.querySelector('.name'), s.name);
    const here = card.querySelector('.tag.here');
    setText(here, t('thisPc'));
    here.classList.toggle('hidden', !s.here);
    // The host's own card is always its "local" one, seen from any page.
    const isHost = Boolean(state.host) && s.local;
    const hostTag = card.querySelector('.tag.host');
    setText(hostTag, t('hostTag'));
    hostTag.classList.toggle('hidden', !isHost);
    const status = displayStatus(s);
    const badge = card.querySelector('.badge');
    setText(badge, I18N.en[`status_${status}`] ? t(`status_${status}`) : status);
    badge.className = `badge ${status}`;
    let address;
    if (s.local) {
      address = managedByHost() ? (state.host.address || '') : `${state.this_station.ip}:${state.this_station.port}`;
    } else {
      const parts = [s.address];
      if (typeof s.offset_ms === 'number') parts.push(`${t('clockOffset')} ${s.offset_ms >= 0 ? '+' : ''}${decimal(s.offset_ms)} ms`);
      if (typeof s.round_trip_ms === 'number') parts.push(`${t('network')} ${decimal(s.round_trip_ms)} ms`);
      address = parts.join(' · ');
    }
    setText(card.querySelector('.address'), address);
    // Ticked = really recorded now (during a recording), or chosen (before).
    const offline = OFFLINE.includes(s.status);
    const picker = card.querySelector('.picker');
    setAttr(picker, 'aria-label', t('screensOf', { name: s.name }));
    // A screen whose recording was lost is not ticked: it is not recorded now.
    const lost = s.lost || [];
    // This PC recorded by another control room: its screens recorded there.
    const elsewhere = s.local && showControllerSummary() ? (state.controller.monitors || []) : null;
    const recorded = elsewhere || (s.active || []).filter((m) => !lost.includes(m));
    const wanted = live || elsewhere ? recorded : (s.selected || []);
    const busy = pending.has(s.id);
    const blocked = busy || ro || stale || (active && !live) || offline || Boolean(elsewhere);
    const indexes = s.monitors.map((m) => m.index);
    for (const [monitor, pick] of card.thumbs) {
      if (!indexes.includes(monitor)) { dropPreview(pick.preview); pick.remove(); card.thumbs.delete(monitor); }
    }
    s.monitors.forEach((m, i) => {
      let pick = card.thumbs.get(m.index);
      if (!pick) { pick = buildPick(card, s.id, m.index); card.thumbs.set(m.index, pick); }
      placeChild(picker, pick, i);
      const box = pick.querySelector('input');
      if (!busy) box.checked = wanted.includes(m.index);
      const isRecorded = (live || Boolean(elsewhere)) && recorded.includes(m.index);
      const last = isRecorded && recordedScreens === 1;
      const off = blocked || last;
      setAttr(box, 'aria-disabled', String(off));
      pick.classList.toggle('off', off);
      pick.title = last ? t('lastScreenHint') : '';
      pick.classList.toggle('on', box.checked);
      pick.classList.toggle('recording', isRecorded);
      setText(pick.querySelector('.pick-rec'), isRecorded ? t('recShort') : '');
      const src = state.sources.find((x) => x.station === s.id && x.monitor === m.index);
      setText(pick.querySelector('.pick-num'), src && src.number != null ? src.number : '');
      setText(pick.querySelector('.pick-text'),
        `${t('screen')} ${m.index}${m.primary ? ` (${t('primary')})` : ''} · ${m.width}×${m.height}`);
      setAttr(pick.querySelector('img'), 'alt', `${s.name} ${t('screen')} ${m.index}`);
      setPreviewRate(pick.preview, PREVIEW.thumb, offline);
    });
    // Sound recorded on this PC: what it plays, and the room around it.
    const soundRow = card.querySelector('.sound-row');
    setAttr(soundRow, 'aria-label', t('soundOf', { name: s.name }));
    setText(soundRow.querySelector('.sound-label'), t('sound'));
    const devices = s.sound_devices || {};
    const known = Object.keys(devices).length > 0;
    const liveSounds = ((s.recording || {}).running ? (s.recording.sounds || []) : []).map((x) => x.source);
    soundRow.querySelectorAll('.sound-pick').forEach((pick) => {
      const box = pick.querySelector('input');
      const source = box.value;
      const missing = known && !devices[source];
      if (!pending.has(`sound:${s.id}`)) box.checked = (s.sound || []).includes(source);
      const off = ro || stale || active || offline || Boolean(elsewhere) || (missing && !box.checked);
      setAttr(box, 'aria-disabled', String(off));
      pick.classList.toggle('off', off);
      pick.classList.toggle('on', box.checked);
      const live = liveSounds.includes(source);
      pick.classList.toggle('recording', live);
      setText(pick.querySelector('.sound-text'), t(`sound_${source}`));
      pick.title = missing ? t(`noSoundDevice_${source}`) : [devices[source], live ? t('soundRecording') : '']
        .filter(Boolean).join(' · ');
    });
    const note = card.querySelector('.note');
    setText(note, t('notInRecording'));
    note.classList.toggle('hidden', !(live && recorded.length === 0 && !offline && !stale && !ro));
    const lostEl = card.querySelector('.lost');
    lostEl.classList.toggle('hidden', !lost.length);
    if (lost.length) setText(lostEl, t('lostScreens', { screens: screensText(lost) }));
    const keyHelp = card.querySelector('.key-help');
    const keyRefused = s.status === 'key_refused';
    keyHelp.classList.toggle('hidden', !keyRefused);
    if (keyRefused) {
      setText(keyHelp.querySelector('p'), t('keyRefusedHelp', { name: s.name }));
      setText(keyHelp.querySelector('code'), state.key_path || 'key.txt');
    }
    const rec = s.recording || {};
    const encoder = s.encoder === 'probing' ? t('probing') : s.encoder;
    const captures = [...new Set(Object.values(s.captures || {}))].join('/');
    let tech = [captures, encoder, gb(s.free_space)].filter(Boolean).join(' · ');
    if (rec.running && rec.frames) tech += ` · ${rec.frames} ${t('frames')}, ${rec.repeated} ${t('repeated')}`;
    setText(card.querySelector('.tech'), tech);
    const ratio = rec.frames ? rec.repeated / rec.frames : 0;
    const problem = offline ? '' : friendly(s.error) || (ratio > 0.05 ? `${decimal((ratio * 100).toFixed(1))} % ${t('repeated')}` : '');
    setText(card.querySelector('.problem'), problem);
    const makeHostBtn = card.querySelector('.make-host');
    setText(makeHostBtn, t('makeHost'));
    setAttr(makeHostBtn, 'aria-label', t('makeHostAria', { name: s.name }));
    makeHostBtn.classList.toggle('hidden', isHost || ro || state.stations.length < 2);
    makeHostBtn.disabled = active || offline || stale;
    const removeBtn = card.querySelector('.remove');
    setText(removeBtn, t('remove'));
    setAttr(removeBtn, 'aria-label', t('removeAria', { name: s.name }));
    removeBtn.classList.toggle('hidden', s.local || s.here || ro);
    removeBtn.disabled = stale || (live ? (s.active || []).length > 0 : active && s.in_session);
  });
}

// --- recording panel -----------------------------------------------------------------

function renderSession() {
  const s = state.session;
  const btn = $('recordBtn');
  const recording = Boolean(s && s.state === 'recording');
  const orphans = !(s && ACTIVE.includes(s.state)) && state.stations.some((x) => x.status === 'recording');
  const running = recording || orphans;
  const busy = Boolean(s && BUSY.includes(s.state));
  const remote = readOnly();
  btn.classList.toggle('recording', running);
  btn.disabled = busy || remote || recordBusy || isStale();
  setText($('recordLabel'), t(running ? 'stop' : 'start'));
  setAttr(btn, 'aria-label', t(running ? 'stop' : 'start'));
  $('timer').classList.toggle('active', running);
  setText($('timer'), clockText(controlledSeconds() ?? (s ? s.duration : 0)));
  let text = t('readyToRecord');
  if (s) {
    text = t(`state_${s.state}`);
    if (['downloading', 'assembling'].includes(s.state) && s.progress != null) text += ` (${Math.round(s.progress * 100)} %)`;
    if (s.error) text += ` : ${friendly(s.error)}`;
  }
  if (remote) text = t('controlledMessage', { who: (state.controller && state.controller.name) || state.controlled_by });
  else if (orphans) text = t('orphans');
  else if (recordBusy === 'start') text = t('startingAll');
  else if (state.schedule && state.schedule.current && recording) {
    text = t('scheduledNow', { name: state.schedule.current.name, end: when(state.schedule.current.end, false) });
  }
  const status = $('statusText');
  setText(status, text);
  status.classList.toggle('warn', Boolean(s && s.error) || orphans);
  const showBar = Boolean(s && ['downloading', 'assembling'].includes(s.state) && s.progress != null);
  $('progress').classList.toggle('hidden', !showBar);
  if (showBar) {
    $('progressFill').style.width = `${(s.progress * 100).toFixed(1)}%`;
    setAttr($('progress'), 'aria-valuenow', String(Math.round(s.progress * 100)));
  }
  $('markerBtn').disabled = !recording || remote;
  $('syncTestBtn').disabled = !recording || remote || Boolean(s && s.validating);
  const events = s ? [
    ...s.switches.map((x) => ({ seconds: x.seconds, text: x.source ? sourceLabel(x.source) : x.name, mark: false })),
    ...(s.markers || []).map((m) => ({ seconds: m.seconds, text: `${t('marker')} · ${m.label}`, mark: true })),
  ].sort((a, b) => a.seconds - b.seconds).slice(-30) : [];
  const key = JSON.stringify(events);
  if (key !== switchesKey) {
    switchesKey = key;
    $('switches').replaceChildren(...events.map((x) => {
      const li = document.createElement('li');
      li.textContent = `${clockText(x.seconds)} · ${x.text}`;
      if (x.mark) li.className = 'mark';
      return li;
    }));
  }
  // Quality and director settings.
  const quality = $('quality');
  const qualities = state.qualities || ['native', '1080p'];
  const optionsKey = `${lang}:${qualities.join(',')}`;
  if (quality.dataset.options !== optionsKey) {
    quality.replaceChildren(...qualities.map((q) => {
      const o = document.createElement('option');
      o.value = q;
      o.textContent = I18N.en[`quality_${q}`] ? t(`quality_${q}`) : q;
      return o;
    }));
    quality.dataset.options = optionsKey;
  }
  if (document.activeElement !== quality && state.quality) quality.value = state.quality;
  $('qualityHint').classList.toggle('hidden', quality.value !== 'max');
  quality.disabled = sessionActive() || remote;
  const cursor = $('cursor');
  if (document.activeElement !== cursor) cursor.value = state.cursor === false ? 'hidden' : 'shown';
  $('cursorHint').classList.toggle('hidden', cursor.value !== 'hidden');
  cursor.disabled = sessionActive() || remote;
  const director = state.director || { mode: 'off' };
  const mode = $('directorMode');
  if (document.activeElement !== mode) mode.value = director.mode || 'off';
  mode.disabled = remote || !state.director;
  const suggestion = director.mode === 'suggest' && director.suggestion && director.suggestion.station !== state.shown
    ? director.suggestion : null;
  $('suggestion').classList.toggle('hidden', !suggestion);
  if (suggestion) {
    setText($('suggestionText'), t('suggestion', { name: sourceLabel(suggestion.station) }));
    $('acceptSuggestion').dataset.source = suggestion.station;
  }
  // "Final video ready" only when this very session ends: not when the page
  // switches to another control room (host designated or released).
  const current = s ? { name: s.name, state: s.state } : null;
  const prev = lastSession;
  if (current && (!prev || prev.name !== current.name || prev.state !== current.state)) {
    const sameSession = prev && prev.name === current.name;
    if (sameSession && current.state === 'done' && ACTIVE.includes(prev.state)) toast(t('finalReady'));
    if (current.state === 'done' || current.state === 'failed') loadSessions();
  }
  lastSession = current;
}

function renderRecBar() {
  const show = sessionLive() && !recordVisible;
  const bar = $('recBar');
  bar.classList.toggle('hidden', !show);
  if (!show) return;
  setText($('recBarTime'), clockText(state.session.duration));
  setText($('recBarShown'), state.shown ? t('onAirToast', { name: sourceLabel(state.shown) }) : '');
}

function renderNotice() {
  const n = currentNotice();
  const show = Boolean(n) && n.id !== dismissedNotice;
  $('noticeLine').classList.toggle('hidden', !show);
  if (show) setText($('noticeText'), coded('notice', n.code, n.params, n.text));
}

function currentNotice() {
  const n = state && state.notice;
  if (!n) return null;
  if (typeof n === 'string') return { id: n, code: null, text: n, params: {} };
  return { id: String(n.id ?? n.text), code: n.code || null, text: n.text || '', params: n.params || {} };
}

function dismissNotice() {
  const n = currentNotice();
  if (!n) return;
  dismissedNotice = n.id;
  sessionStorage.setItem('syncscreen.notice', n.id);
  $('main').focus();
  render();
}

function renderStale(stale) {
  document.body.classList.toggle('stale', stale);
  const line = $('staleLine');
  line.classList.toggle('hidden', !stale || !lastFreshAt);
  if (stale && lastFreshAt) setText(line, t('lastState', { time: timeOfDay(lastFreshAt) }));
}

function renderHost() {
  const host = state.host;
  const banner = $('hostBanner');
  const badge = $('hostBadge');
  banner.classList.toggle('hidden', !host);
  badge.classList.toggle('hidden', !host);
  if (!host) return;
  const release = $('releaseHost');
  if (host.self) {
    setText($('hostText'), t('hostIsThis'));
    setText($('hostDetail'), (host.conflicts || []).join(' ; '));
    setText(release, t('stopBeingHost'));
    setText(badge, t('hostBadge'));
    banner.classList.remove('warn');
  } else {
    const name = host.name || host.address;
    const down = host.reachable === false;
    setText($('hostText'), down ? t('hostUnreachable', { name }) : t('hostIsOther', { name }));
    // Never the raw system error: the time of the last state received instead.
    setText($('hostDetail'), down ? (lastFreshAt ? t('lastState', { time: timeOfDay(lastFreshAt) }) : '') : host.address || '');
    setText(release, t('releaseHost'));
    setText(badge, t('managedBy', { name }));
    banner.classList.toggle('warn', down);
  }
  release.disabled = sessionActive() && host.reachable !== false;
}

function renderHostVideos() {
  const show = managedByHost();
  $('hostVideos').classList.toggle('hidden', !show);
  if (!show) return;
  const host = state.host;
  setText($('hostVideosText'), t('finalOnHost', { name: host.name || host.address }));
  const link = $('hostVideosLink');
  link.classList.add('hidden');  // pages answer their own PC only
}

function renderAddPanel() {
  const path = state.key_path;
  $('keyFile').classList.toggle('hidden', !path);
  if (path) setText($('keyPath'), path);
  $('openKeyFolder').classList.toggle('hidden', !path || !isLocalPage());
}

// --- scheduled recordings ---------------------------------------------------------------

function when(iso, withDay = true) {
  if (!iso) return '';
  const options = withDay ? { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }
    : { hour: '2-digit', minute: '2-digit' };
  return new Date(iso).toLocaleString(lang === 'fr' ? 'fr-FR' : 'en-GB', options);
}

function repeatText(repeat) {
  if (!repeat) return t('repeat_once');
  if (repeat.every === 'day') return t('everyDay');
  const names = t('days').split(',');
  return (repeat.days || []).map((d) => names[d]).join(', ');
}

function setupScheduleForm() {
  const days = $('schedDays');
  const names = t('days').split(',');
  if (!days.querySelector('label')) {
    names.forEach((_, i) => {
      const label = document.createElement('label');
      label.className = 'day';
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.value = i;
      label.append(box, document.createElement('span'));
      days.appendChild(label);
    });
  }
  days.querySelectorAll('label span').forEach((span, i) => setText(span, names[i]));
  if (!$('schedStart').value) {
    const soon = new Date(Date.now() + 10 * 60000);
    soon.setSeconds(0, 0);
    const local = new Date(soon.getTime() - soon.getTimezoneOffset() * 60000);
    $('schedStart').value = local.toISOString().slice(0, 16);
  }
}

function buildScheduleRow() {
  const li = document.createElement('li');
  li.innerHTML = `<div><div class="name"></div><div class="small"></div></div>
    <div class="files"><label class="switch small"><input type="checkbox"> <span></span></label>
    <button class="btn small" type="button"></button></div>`;
  const box = li.querySelector('input');
  box.addEventListener('change', async () => {
    try { await api(`/api/schedule/${encodeURIComponent(li.entry.id)}`, { enabled: box.checked }); }
    catch (err) { showError(err); box.checked = !box.checked; }
  });
  li.querySelector('button').addEventListener('click', async () => {
    const e = li.entry;
    if (!(await confirmDialog(t('confirmUnschedule', { name: e.name }), { ok: t('delete') }))) return;
    try { await api(`/api/schedule/${encodeURIComponent(e.id)}/remove`, {}); toast(t('unscheduled')); }
    catch (err) { showError(err); }
  });
  return li;
}

const scheduleEmpty = document.createElement('li');
scheduleEmpty.className = 'muted small';

function renderSchedule() {
  const panel = $('schedulePanel');
  const sched = state.schedule;
  panel.classList.toggle('hidden', !sched);
  if (!sched) return;
  setText($('scheduleNext'), sched.next ? t('scheduleNext', { when: when(sched.next.start) }) : '');
  setText($('scheduleError'), historyText(sched.last_error || ''));
  $('scheduleError').classList.toggle('hidden', !sched.last_error);
  const list = $('scheduleList');
  const entries = sched.entries || [];
  const ids = new Set(entries.map((e) => e.id));
  for (const [id, row] of scheduleRows) {
    if (!ids.has(id)) { row.remove(); scheduleRows.delete(id); }
  }
  if (!entries.length) {
    setText(scheduleEmpty, t('scheduleNone'));
    placeChild(list, scheduleEmpty, 0);
  } else {
    scheduleEmpty.remove();
  }
  entries.forEach((e, i) => {
    let row = scheduleRows.get(e.id);
    if (!row) { row = buildScheduleRow(); scheduleRows.set(e.id, row); }
    row.entry = e;
    placeChild(list, row, i);
    row.className = 'item' + (e.running ? ' running' : '') + (e.enabled ? '' : ' off');
    setText(row.querySelector('.name'), e.name + (e.running ? ` · ${t('running')}` : ''));
    setText(row.querySelector('.small'),
      [when(e.next_start || e.start), t('minutes', { n: Math.round(e.duration / 60) }), repeatText(e.repeat)].join(' · '));
    const box = row.querySelector('input');
    if (document.activeElement !== box) box.checked = e.enabled;
    setText(row.querySelector('.switch span'), t('enabled'));
    setText(row.querySelector('button'), t('delete'));
  });
  const history = (sched.history || []).slice(0, 5);
  const key = `${lang}:${JSON.stringify(history)}`;
  if (key !== historyKey) {
    historyKey = key;
    $('scheduleHistory').replaceChildren(...history.map((h) => {
      const li = document.createElement('li');
      li.className = `small h-${h.status}`;
      const message = historyText(h.message);
      li.textContent = `${when(h.start)} · ${h.name} · ${t(`status_${h.status}`)}${message ? ` (${message})` : ''}`;
      return li;
    }));
  }
}

async function addSchedule(event) {
  event.preventDefault();
  const repeatMode = $('schedRepeat').value;
  const entry = {
    start: $('schedStart').value,
    duration: Math.round(Number($('schedDuration').value) * 60),
    screens: Object.fromEntries((state ? state.stations : []).filter((s) => s.selected.length).map((s) => [s.id, s.selected])),
  };
  if ($('schedName').value.trim()) entry.name = $('schedName').value.trim();
  if (state && state.shown) entry.shown = state.shown;
  if (repeatMode === 'day') entry.repeat = { every: 'day' };
  if (repeatMode === 'week') {
    entry.repeat = { every: 'week', days: [...$('schedDays').querySelectorAll('input:checked')].map((b) => Number(b.value)) };
  }
  try {
    await api('/api/schedule', entry);
    toast(t('scheduled'));
    $('schedName').value = '';
  } catch (err) { showError(err); }
}

function render() {
  if (!state) return;
  const stale = isStale();
  const viewer = state.viewer || state.this_station;
  setText($('thisStation'), `${viewer.name} · ${viewer.ip}:${viewer.port}`);
  renderStale(stale);
  renderNotice();
  renderHost();
  renderControlled();
  renderSchedule();
  renderSources();
  renderStations();
  renderSession();
  renderRecBar();
  renderAddPanel();
  renderHostVideos();
}

// --- actions --------------------------------------------------------------------------

async function switchTo(id) {
  if (!state || readOnly() || isStale() || id === state.shown) return;
  const src = state.sources.find((s) => s.id === id);
  if (src && !switchable(src)) return;
  localSwitch = { id, at: Date.now() };
  try { applyState(await api('/api/control/switch', { source: id })); }
  catch (err) { localSwitch = null; showError(err); }
}

async function toggleSound(stationId, card) {
  const sound = [...card.querySelectorAll('.sound-pick input')].filter((b) => b.checked).map((b) => b.value);
  pending.add(`sound:${stationId}`);
  try { applyState(await api(`${stationPath(stationId)}/sound`, { sound })); }
  catch (err) { showError(err); }
  finally { pending.delete(`sound:${stationId}`); render(); }
}

async function toggleScreen(stationId, card) {
  const boxes = [...card.querySelectorAll('.picker input')];
  const monitors = boxes.filter((b) => b.checked).map((b) => Number(b.value));
  const live = sessionLive();
  const station = stationOf(stationId);
  const before = new Set((station && (live ? station.active : station.selected)) || []);
  pending.add(stationId);
  render();
  try {
    applyState(await api(`${stationPath(stationId)}/monitors`, { monitors }, 120000));
    const after = stationOf(stationId);
    if (live && after) {
      monitors.filter((m) => !before.has(m)).forEach((m) => toast(t('screenAdded', { name: screenLabel(after, m) })));
      [...before].filter((m) => !monitors.includes(m)).forEach((m) => toast(t('screenRemoved', { name: screenLabel(after, m) })));
    }
  } catch (err) {
    showError(err);
  } finally {
    pending.delete(stationId);
    render();
  }
}

async function toggleRecording() {
  const btn = $('recordBtn');
  const running = btn.classList.contains('recording');
  if (running && !(await confirmDialog(t('confirmStop'), { ok: t('stop') }))) return;
  recordBusy = running ? 'stop' : 'start';
  render();
  try {
    if (running) {
      applyState(await api('/api/control/stop', {}, 300000));
      toast(t('stopped'));
    } else {
      await startRecording([]);
    }
  } catch (err) {
    showError(err);
  } finally {
    recordBusy = false;
    render();
  }
}

async function startRecording(exclude) {
  try {
    applyState(await api('/api/control/start', { shown: state ? state.shown : null, exclude }, 180000));
    toast(t('started'));
  } catch (err) {
    const missing = (err.status === 409 && err.data && err.data.unavailable) || [];
    if (!missing.length) throw err;
    const names = joinList(missing.map((id) => (stationOf(id) || { name: id }).name));
    const many = missing.length > 1;
    const yes = await confirmDialog(t('startWithoutTitle', { names }), {
      detail: t(many ? 'startWithoutManyDetail' : 'startWithoutOneDetail', { names }),
      ok: t(many ? 'startWithoutMany' : 'startWithoutOne'), danger: false,
    });
    if (yes) await startRecording(exclude.concat(missing));
  }
}

async function removeStation(stationId) {
  const station = stationOf(stationId);
  if (!station || !(await confirmDialog(t('confirmRemove', { name: station.name }), { ok: t('remove') }))) return;
  try {
    applyState(await api(`${stationPath(stationId)}/remove`, {}));
    toast(t('removed', { name: station.name }));
  } catch (err) { showError(err); }
}

async function makeHost(stationId) {
  const station = stationOf(stationId);
  if (!station || !(await confirmDialog(t('confirmHost', { name: station.name }), { danger: false }))) return;
  try {
    await api('/api/host/designate', { station: stationId }, 90000);
    toast(t('hostSet', { name: station.name }));
  } catch (err) { showError(err); }
}

async function releaseHost() {
  if (!(await confirmDialog(t('confirmRelease')))) return;
  try {
    applyState(await api('/api/host/release', {}, 30000));
    toast(t('hostReleased'));
  } catch (err) { showError(err); }
}

async function addStation(event, address) {
  if (event) event.preventDefault();
  const field = $('address');
  const value = (address || field.value).trim();
  if (!value) return;
  try {
    applyState(await api('/api/control/stations', { address: value }, 30000));
    if (!address) field.value = '';
    // Only the PC just added leaves the list of PCs found.
    const zone = $('found');
    const hadFocus = zone.contains(document.activeElement);
    if (foundStations) foundStations = foundStations.filter((f) => f.address !== value);
    [...zone.children].forEach((el) => { if (el.dataset.address === value) el.remove(); });
    if (hadFocus) field.focus();
    toast(t('added'));
  } catch (err) { showError(err); }
}

// PCs answered by the last network search (kept to redraw them in the
// other language).
let foundStations = null;

function renderFound() {
  const zone = $('found');
  zone.replaceChildren();
  if (!foundStations) return;
  if (!foundStations.length) { zone.textContent = t('nothingFound'); return; }
  foundStations.forEach((f) => {
    const twin = foundStations.some((o) => o !== f && o.name === f.name);
    const shown = twin ? f.address : f.address.replace(/:\d+$/, '');
    let el;
    if (f.key_ok === false) {
      el = document.createElement('span');
      el.className = 'found-item key';
      el.textContent = `${f.name} (${shown}) · ${t('keyDifferent')}`;
      el.title = t('keyFoundHelp', { name: f.name });
    } else {
      el = document.createElement('button');
      el.className = 'btn primary';
      el.type = 'button';
      el.textContent = t('addFound', { name: f.name, address: shown });
      el.addEventListener('click', () => addStation(null, f.address));
    }
    el.dataset.address = f.address;
    zone.appendChild(el);
  });
}

async function discoverStations() {
  foundStations = null;
  $('found').textContent = t('searching');
  try {
    foundStations = await api('/api/control/discover');
    renderFound();
  } catch (err) { renderFound(); showError(err); }
}

async function addMarker(fromHere = false) {
  const count = ((state && state.session && state.session.markers) || []).length + 1;
  const label = `${t('marker')} ${count}`;
  try {
    if (fromHere) await api('/api/mark-here', { label });
    else applyState(await api('/api/control/marker', { label }));
    toast(t('markerAdded'));
  } catch (err) { showError(err); }
}

async function showThisPc() {
  try { await api('/api/show-this-pc', {}); toast(t('shownNow')); }
  catch (err) { showError(err); }
}

function fileLink(session, name, text, className) {
  const a = document.createElement('a');
  a.className = className;
  a.href = `/api/files/${encodeURIComponent(session)}/${encodeURIComponent(name)}`;
  a.textContent = text;
  return a;
}

async function loadSessions() {
  let list;
  try { list = await api('/api/sessions'); } catch (err) { return; }
  const zone = $('sessions');
  if (!list.length) {
    const p = document.createElement('p');
    p.className = 'muted';
    p.textContent = t('noRecording');
    zone.replaceChildren(p);
    return;
  }
  const local = isLocalPage();
  zone.replaceChildren(...list.map((s) => {
    const item = document.createElement('div');
    item.className = 'item';
    const left = document.createElement('div');
    const title = document.createElement('div');
    title.className = 'name';
    title.textContent = s.name;
    const sub = document.createElement('div');
    sub.className = 'small';
    sub.textContent = s.final ? t('finalReady') : s.interrupted ? t('interrupted') : t('stationVideos');
    left.append(title, sub);
    const files = document.createElement('div');
    files.className = 'files';
    // The final video, the report and the edit lists first.
    const all = s.files || [];
    const final = all.find((f) => f.name === 'final.mp4');
    if (final) files.appendChild(fileLink(s.name, final.name, `${t('finalVideo')} · ${size(final.size)}`, 'btn small primary'));
    if (s.interrupted && !s.final) {
      const recover = document.createElement('button');
      recover.className = 'btn small primary';
      recover.type = 'button';
      recover.textContent = t('recoverSession');
      recover.addEventListener('click', async () => {
        recover.disabled = true;
        try {
          applyState(await api(`/api/sessions/${encodeURIComponent(s.name)}/recover`, {}, 60000));
          toast(t('recoverStarted'));
        } catch (err) { recover.disabled = false; showError(err); }
      });
      files.appendChild(recover);
    }
    if (s.report) {
      const report = document.createElement('a');
      report.className = 'btn small';
      report.href = `/sessions/${encodeURIComponent(s.name)}/report`;
      report.target = '_blank';
      report.rel = 'noopener';
      report.textContent = t('syncReport');
      files.appendChild(report);
    }
    (s.exports || []).forEach((name) => {
      const a = fileLink(s.name, name, name.split('.').pop().toUpperCase(), 'btn small ghost');
      a.title = t('exportFor');
      files.appendChild(a);
    });
    if (local) {
      const open = document.createElement('button');
      open.className = 'btn small';
      open.type = 'button';
      open.textContent = t('folder');
      open.addEventListener('click', () => api(`/api/sessions/${encodeURIComponent(s.name)}/open`, {}).catch(showError));
      const del = document.createElement('button');
      del.className = 'btn small';
      del.type = 'button';
      del.textContent = t('delete');
      del.addEventListener('click', async () => {
        if (!(await confirmDialog(t('confirmDelete', { name: s.name }), { ok: t('delete') }))) return;
        try { await api(`/api/sessions/${encodeURIComponent(s.name)}/delete`, {}); toast(t('deleted')); loadSessions(); }
        catch (err) { showError(err); }
      });
      files.append(open, del);
    }
    item.append(left, files);
    // The source files of each screen, folded.
    const sources = all.filter((f) => f.name !== 'final.mp4');
    if (sources.length) {
      const details = document.createElement('details');
      details.className = 'source-files';
      const summary = document.createElement('summary');
      summary.textContent = t('sourceFiles', { n: sources.length });
      const box = document.createElement('div');
      box.className = 'files';
      sources.forEach((f) => box.appendChild(fileLink(s.name, f.name, `${f.name} · ${size(f.size)}`, 'btn small')));
      details.append(summary, box);
      item.appendChild(details);
    }
    return item;
  }));
}

// --- assistant ------------------------------------------------------------------------

let assistantStatus = null;
let assistantTimer = null;
const PROVIDERS = { anthropic: 'Claude (Anthropic)', openai: 'OpenAI', ollama: 'Ollama' };

async function loadAssistantStatus() {
  try { assistantStatus = await api('/api/assistant/status', undefined, 10000); }
  catch (err) { assistantStatus = null; }
  renderAssistant();
}

function renderAssistant() {
  const st = assistantStatus;
  const privacy = $('assistantPrivacy');
  const setup = $('assistantSetup');
  const local = renderLocalAi(st);
  privacy.classList.toggle('hidden', !st || local);
  // Old servers without the setup route: the reason, in English, folded.
  setup.classList.toggle('hidden', !st || st.available || !st.error || Boolean(localSetup));
  if (st) {
    let text;
    if (!st.available) text = t('privacyNone');
    else if (st.privacy === 'local' || (st.privacy == null && st.local)) text = t('privacyLocal', { model: st.model || st.provider });
    else {
      const provider = PROVIDERS[st.provider] || st.provider || '';
      text = t(st.vision ? 'privacyOnline' : 'privacyOnlineText', { provider, model: st.model || '' });
    }
    setText(privacy, text);
    if (!st.available && st.error) setText($('assistantSetupText'), st.error);
  }
  const voice = st && st.voice && st.voice.available && window.isSecureContext && 'MediaRecorder' in window
    && navigator.mediaDevices && navigator.mediaDevices.getUserMedia;
  $('micBtn').classList.toggle('hidden', !voice);
  $('micBtn').title = recorder ? t('listening') : t('dictate');
}

// --- local AI, installed on demand (no model ships with SyncScreen) --------------------

// Models offered, from the largest to the smallest.
const LOCAL_MODELS = [
  { model: 'qwen3.5:9b', size_gb: 6.6 },
  { model: 'qwen3.5:4b', size_gb: 3.4 },
  { model: 'qwen3.5:2b', size_gb: 2.7 },
];
const OLLAMA_SITE = 'https://ollama.com/download';
const SETUP_ERRORS = [
  [/^Install Ollama from/i, 'localAiErrNoInstaller'],
  [/^Ollama could not be installed/i, 'localAiErrInstall'],
  [/^Ollama is installed but does not answer/i, 'localAiErrStart'],
  [/^Ollama did not answer/i, 'localAiErrAnswer'],
  [/^The model (\S+) was not installed/i, 'localAiErrModel'],
  [/^An installation is already running/i, 'localAiErrBusy'],
];
let localSetup = null;  // last answer of /api/assistant/setup, null when unknown
let localSetupChecking = false;  // first answer still awaited (Ollama may be starting)
let localSetupTimer = null;
let localModelsKey = '';
let localManualKey = '';

async function loadLocalSetup() {
  if (!localSetup) {
    localSetupChecking = true;
    renderAssistant();
  }
  let next;
  try { next = await api('/api/assistant/setup', undefined, 15000); }
  catch (err) { next = err.status === 404 ? null : localSetup; }
  localSetupChecking = false;
  applyLocalSetup(next);
}

// While an installation runs, its progress is read every second.
function applyLocalSetup(next) {
  const before = localSetup && localSetup.job ? localSetup.job.state : null;
  localSetup = next;
  const job = (next && next.job) || {};
  clearTimeout(localSetupTimer);
  if (job.state === 'running') localSetupTimer = setTimeout(loadLocalSetup, 1000);
  if (before === 'running' && job.state === 'done') {
    toast(t('localAiReady'));
    // The server looks for the new model right after: ask again if too early.
    loadAssistantStatus().then(() => {
      if (!assistantStatus || !assistantStatus.available) setTimeout(loadAssistantStatus, 2000);
    });
  }
  renderAssistant();
}

function recommendedModel() {
  const rec = localSetup && localSetup.recommended;
  return rec && rec.model ? rec : LOCAL_MODELS[1];
}

function modelSize(model) {
  const rec = recommendedModel();
  if (rec.model === model && rec.size_gb) return rec.size_gb;
  const known = LOCAL_MODELS.find((m) => m.model === model);
  return known ? known.size_gb : null;
}

function gbOf(bytes) { return decimal((bytes / 1e9).toFixed(1)); }

// The model answers on this PC (not on another PC of the network).
function onThisPc(url) { return !url || /^https?:\/\/(localhost|127\.|\[::1\])/i.test(url); }

function setupErrorText(raw) {
  const text = String(raw || '');
  for (const [pattern, key] of SETUP_ERRORS) {
    const match = text.match(pattern);
    if (match) return t(key, { model: match[1] || '' });
  }
  if (lang === 'en' && text && !RAW_ERROR.test(text) && text.length < 200) return text;
  return t('localAiErrOther');
}

function buildModelChoices() {
  const select = $('localAiModel');
  const rec = recommendedModel();
  const key = `${lang}|${rec.model}`;
  if (key === localModelsKey) return;
  localModelsKey = key;
  const chosen = select.value;
  const models = LOCAL_MODELS.some((m) => m.model === rec.model) ? LOCAL_MODELS : LOCAL_MODELS.concat([rec]);
  const first = document.createElement('option');
  first.value = '';
  first.hidden = true;
  first.textContent = t('localAiOther');
  select.replaceChildren(first, ...models.map((m) => {
    const option = document.createElement('option');
    option.value = m.model;
    const size = decimal(modelSize(m.model));
    option.textContent = t(m.model === rec.model ? 'localAiBest' : 'localAiOption', { model: m.model, size });
    return option;
  }));
  select.value = models.some((m) => m.model === chosen) ? chosen : '';
}

// "Install Ollama from ollama.com": the site name is the link.
function renderManual(el) {
  const ollama = (localSetup && localSetup.ollama) || {};
  const href = /^https:\/\//.test(ollama.download || '') ? ollama.download : OLLAMA_SITE;
  const key = `${lang}|${href}`;
  if (key === localManualKey) return;
  localManualKey = key;
  const [before, after] = (I18N[lang].localAiManual || I18N.en.localAiManual).split('{link}');
  const link = document.createElement('a');
  link.href = href;
  link.target = '_blank';
  link.rel = 'noopener';
  link.textContent = 'ollama.com';
  el.replaceChildren(document.createTextNode(`${t('localAiNone')} ${before}`), link, document.createTextNode(after || ''));
}

// Returns true when the block is shown (it then replaces the privacy line).
function renderLocalAi(st) {
  const box = $('localAi');
  const setup = localSetup;
  const job = (setup && setup.job) || {};
  const running = job.state === 'running';
  const localHere = Boolean(st && st.available && (st.privacy === 'local' || st.local) && onThisPc(st.url));
  if (!setup && localSetupChecking) {  // the first look can take a few seconds
    box.classList.remove('hidden');
    localManualKey = '';
    setText($('localAiText'), t('localAiChecking'));
    ['localAiInstall', 'localAiProgress', 'localAiError'].forEach((id) => $(id).classList.add('hidden'));
    return true;
  }
  const show = Boolean(setup) && (running || Boolean(st && (!st.available || localHere)));
  box.classList.toggle('hidden', !show);
  if (!show) return false;
  const ollama = setup.ollama || {};
  const ready = localHere && !running;
  const manual = !ready && !running && !ollama.installed && !setup.can_install;
  const text = $('localAiText');
  if (manual) renderManual(text);
  else {
    localManualKey = '';
    let line = t('localAiNone');
    if (ready) line = t('localAiOn', { model: st.model || '' });
    else if (running) line = t('localAiInstalling');
    setText(text, line);
  }
  // Install button, with the model of the size chosen.
  const offer = !ready && !running && !manual;
  $('localAiInstall').classList.toggle('hidden', !offer);
  if (offer) {
    buildModelChoices();
    const model = $('localAiModel').value || recommendedModel().model;
    setText($('localAiBtn'), t('localAiInstall', { model, size: decimal(modelSize(model)) }));
  }
  // Progress of the running installation.
  $('localAiProgress').classList.toggle('hidden', !running);
  if (running) {
    const bar = $('localAiBar');
    const known = job.step === 'model' && job.total > 0;
    const pct = known ? Math.min(100, Math.floor((job.done / job.total) * 100)) : null;
    let step = t('localAiStepOllama');
    if (job.step === 'load') step = t('localAiStepLoad');
    if (job.step === 'model') {
      step = known ? t('localAiProgress', { done: gbOf(job.done || 0), total: gbOf(job.total), pct }) : t('localAiStepModel');
    }
    setText($('localAiStep'), step);
    bar.classList.toggle('indeterminate', !known);
    $('localAiFill').style.width = known ? `${pct}%` : '';
    if (known) setAttr(bar, 'aria-valuenow', String(pct));
    else bar.removeAttribute('aria-valuenow');
  }
  // The last installation failed: its reason, translated (the original in the tooltip).
  const failed = job.state === 'failed' && !ready;
  const error = $('localAiError');
  error.classList.toggle('hidden', !failed);
  if (failed) {
    setText(error, setupErrorText(job.error));
    setAttr(error, 'title', job.error || '');
  }
  return !(st && st.available && !localHere);
}

async function installLocalAi() {
  const model = $('localAiModel').value || recommendedModel().model;
  const button = $('localAiBtn');
  button.disabled = true;
  try {
    applyLocalSetup(await api('/api/assistant/setup', { model }, 30000));
  } catch (err) {
    if (err.code) showError(err);
    else toast(setupErrorText(err.message), true);
  } finally {
    button.disabled = false;
  }
}

// The reason (in English, from the server) stays readable in the tooltip and
// in the install hint under the privacy line.
function assistantError(err) {
  const line = chatLine('err', errorText(err));
  if (err.code === 'assistant_unavailable' && err.message) line.title = err.message;
  if (err.code === 'assistant_unavailable') loadAssistantStatus();
}

// What the assistant did, in the page's language. The server sends the tool,
// its parameters and an English summary, kept as the fallback.
function actionText(a) {
  if (typeof a === 'string') return a;
  if (!a) return '';
  if (a.ok === false) return a.code ? coded('err', a.code, a.params, a.summary) : t('act_failed');
  const p = a.params || {};
  const station = p.station ? stationOf(p.station) : null;
  let key = `act_${a.tool}`;
  const vars = { ...p };
  if (a.tool === 'show_source') vars.what = sourceLabel(p.source) || p.name;
  if (a.tool === 'set_screens') {
    vars.name = station ? station.name : p.name;
    vars.list = joinList((p.screens || []).map(String));
    if (!(p.screens || []).length) key = 'act_set_screens_none';
  }
  if (a.tool === 'look_at_screen') {
    const name = station ? station.name : p.name;
    vars.what = p.screen != null ? `${name} · ${t('screen')} ${p.screen}` : name;
    if (p.blind) key = 'act_look_blind';
  }
  if (!(key in I18N.en)) return friendly(a.summary);
  const needed = [...I18N.en[key].matchAll(/\{(\w+)\}/g)].map((m) => m[1]);
  if (!needed.every((n) => vars[n] != null && vars[n] !== '')) return friendly(a.summary);
  return t(key, vars);
}

function chatLine(kind, text, actions) {
  const li = document.createElement('li');
  li.className = kind;
  li.textContent = text;
  if (actions && actions.length) {
    const acts = document.createElement('div');
    acts.className = 'acts';
    actions.forEach((a) => {
      const span = document.createElement('span');
      span.textContent = actionText(a);
      if (a && a.ok === false) {
        span.className = 'ko';
        if (a.summary) span.title = a.summary;
      }
      acts.appendChild(span);
    });
    li.appendChild(acts);
  }
  $('chat').appendChild(li);
  $('chat').scrollTop = $('chat').scrollHeight;
  return li;
}

function showAnswer(answer) {
  const li = chatLine('bot', answer.reply || '', answer.actions);
  if (!answer.confirm) return;
  const row = document.createElement('div');
  row.className = 'confirm-row';
  [[true, 'yes', 'btn small primary'], [false, 'no', 'btn small']].forEach(([value, key, className]) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = className;
    b.textContent = t(key);
    b.addEventListener('click', () => answerConfirm(value, row));
    row.appendChild(b);
  });
  li.appendChild(row);
  row.firstElementChild.focus();
}

async function answerConfirm(answer, row) {
  row.querySelectorAll('button').forEach((b) => { b.disabled = true; });
  chatLine('user', t(answer ? 'yes' : 'no'));
  const waiting = chatLine('bot thinking', t('thinking'));
  try {
    const reply = await api('/api/assistant/confirm', { answer, language: lang }, 120000);
    row.remove();
    waiting.remove();
    showAnswer(reply);
  } catch (err) {
    waiting.remove();
    assistantError(err);
    row.querySelectorAll('button').forEach((b) => { b.disabled = false; });
  }
  $('chatInput').focus();
}

async function askAssistant(event) {
  if (event) event.preventDefault();
  const input = $('chatInput');
  const message = input.value.trim();
  if (!message) return;
  input.value = '';
  // A new message drops a question left unanswered.
  $('chat').querySelectorAll('.confirm-row').forEach((row) => row.remove());
  chatLine('user', message);
  const waiting = chatLine('bot thinking', t('thinking'));
  $('chatSend').disabled = true;
  try {
    const answer = await api('/api/assistant', { message, language: lang }, 120000);
    waiting.remove();
    showAnswer(answer);
  } catch (err) {
    waiting.remove();
    assistantError(err);
  } finally {
    $('chatSend').disabled = false;
    if (!$('chat').querySelector('.confirm-row')) input.focus();
  }
}

// Voice: recorded here, transcribed on this PC by the server.
let recorder = null;

async function toggleMic() {
  if (recorder) { recorder.stop(); return; }
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
  catch (err) { toast(t('micDenied'), true); return; }
  const chunks = [];
  const type = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus'].find((x) => MediaRecorder.isTypeSupported(x));
  const rec = new MediaRecorder(stream, type ? { mimeType: type, audioBitsPerSecond: 24000 } : {});
  const mic = $('micBtn');
  const limit = setTimeout(() => { if (rec.state !== 'inactive') rec.stop(); }, 20000);
  rec.addEventListener('dataavailable', (e) => { if (e.data.size) chunks.push(e.data); });
  rec.addEventListener('stop', () => {
    clearTimeout(limit);
    stream.getTracks().forEach((track) => track.stop());
    recorder = null;
    mic.classList.remove('listening');
    setAttr(mic, 'aria-pressed', 'false');
    mic.title = t('dictate');
    const blob = new Blob(chunks, { type: rec.mimeType });
    if (blob.size) sendVoice(blob);
  });
  recorder = rec;
  rec.start();
  mic.classList.add('listening');
  setAttr(mic, 'aria-pressed', 'true');
  mic.title = t('listening');
}

function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',')[1] || '');
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}

async function sendVoice(blob) {
  const waiting = chatLine('bot thinking', t('thinking'));
  try {
    const audio = await blobToBase64(blob);
    const answer = await api('/api/assistant/voice', { audio, language: lang, ask: true }, 120000);
    waiting.remove();
    if (!answer.transcript) { chatLine('err', t('noSpeech')); return; }
    chatLine('user', answer.transcript);
    showAnswer(answer);
  } catch (err) {
    waiting.remove();
    assistantError(err);
  }
}

// --- keyboard, layout, start --------------------------------------------------------------

document.addEventListener('keydown', (event) => {
  if (event.defaultPrevented || event.ctrlKey || event.altKey || event.metaKey) return;
  if (event.target.closest && event.target.closest('input:not([type=checkbox]), select, textarea, dialog, [contenteditable="true"]')) return;
  if (event.key === 'm' || event.key === 'M') {
    if (readOnly()) addMarker(true);
    else if (!$('markerBtn').disabled) addMarker(false);
    return;
  }
  if (!state || !/^[1-9]$/.test(event.key) || showControllerSummary()) return;
  // Screen numbers are fixed: the key is the number shown on the screen.
  const n = Number(event.key);
  const src = state.sources.find((s, i) => (s.number ?? i + 1) === n);
  if (src && switchable(src)) {
    event.preventDefault();
    switchTo(src.id);
  }
});

function applyLanguage() {
  document.documentElement.lang = lang;
  document.querySelectorAll('[data-i18n]').forEach((el) => { setText(el, t(el.dataset.i18n)); });
  document.querySelectorAll('[data-i18n-placeholder]').forEach((el) => { el.placeholder = t(el.dataset.i18nPlaceholder); });
  document.querySelectorAll('[data-i18n-aria]').forEach((el) => { el.setAttribute('aria-label', t(el.dataset.i18nAria)); });
  $('recordBtn').title = t('keyHint');
  $('langBtn').textContent = lang === 'fr' ? 'EN' : 'FR';
  switchesKey = '';
  historyKey = '';
  setupScheduleForm();
  renderAssistant();
  if (foundStations) renderFound();
  render();
  refreshLink();
  loadSessions();
}

// On a phone the record panel is fixed at the bottom: the page keeps room
// for it, whatever its real height.
function watchRecordPanel() {
  const panel = $('recordPanel');
  const update = () => {
    const fixed = getComputedStyle(panel).position === 'fixed';
    const space = fixed ? Math.ceil(panel.getBoundingClientRect().height) + 8 + 16 : 0;
    document.documentElement.style.setProperty('--record-space', `${space}px`);
  };
  if ('ResizeObserver' in window) new ResizeObserver(update).observe(panel);
  window.addEventListener('resize', update);
  update();
  if ('IntersectionObserver' in window) {
    new IntersectionObserver((entries) => {
      recordVisible = entries[entries.length - 1].isIntersecting;
      if (state) renderRecBar();
    }, { rootMargin: '-72px 0px 0px 0px' }).observe(panel);
  }
}

document.addEventListener('DOMContentLoaded', () => {
  $('langBtn').addEventListener('click', () => {
    lang = lang === 'fr' ? 'en' : 'fr';
    localStorage.setItem('syncscreen.lang', lang);
    applyLanguage();
  });
  $('recordBtn').addEventListener('click', toggleRecording);
  $('addForm').addEventListener('submit', (e) => addStation(e));
  $('discoverBtn').addEventListener('click', discoverStations);
  $('openKeyFolder').addEventListener('click', () => api('/api/key/open-folder', {}).catch(showError));
  $('showThisPc').addEventListener('click', showThisPc);
  $('stopThisPc').addEventListener('click', stopThisPc);
  $('markerBtn').addEventListener('click', () => addMarker(false));
  $('markHere').addEventListener('click', () => addMarker(true));
  $('releaseHost').addEventListener('click', releaseHost);
  $('noticeClose').addEventListener('click', dismissNotice);
  $('acceptSuggestion').addEventListener('click', (e) => switchTo(e.currentTarget.dataset.source));
  $('quality').addEventListener('change', async (e) => {
    $('qualityHint').classList.toggle('hidden', e.target.value !== 'max');
    try { applyState(await api('/api/control/quality', { quality: e.target.value })); }
    catch (err) { showError(err); render(); }
  });
  $('cursor').addEventListener('change', async (e) => {
    $('cursorHint').classList.toggle('hidden', e.target.value !== 'hidden');
    try { applyState(await api('/api/control/cursor', { cursor: e.target.value === 'shown' })); }
    catch (err) { showError(err); render(); }
  });
  $('directorMode').addEventListener('change', async (e) => {
    try { applyState(await api('/api/control/director', { mode: e.target.value })); }
    catch (err) { showError(err); render(); }
  });
  $('syncTestBtn').addEventListener('click', async () => {
    try { applyState(await api('/api/control/validate', { count: 5, interval: 1.5 })); toast(t('syncTestStarted')); }
    catch (err) { showError(err); }
  });
  $('scheduleForm').addEventListener('submit', addSchedule);
  $('schedRepeat').addEventListener('change', (e) => $('schedDays').classList.toggle('hidden', e.target.value !== 'week'));
  // The assistant only answers on this PC.
  const assistant = $('assistantPanel');
  assistant.classList.toggle('hidden', !isLocalPage());
  assistant.addEventListener('toggle', () => {
    clearInterval(assistantTimer);
    if (assistant.open) {
      loadAssistantStatus();
      loadLocalSetup();
      assistantTimer = setInterval(() => {
        loadAssistantStatus();
        if (!localSetup || !localSetup.job || localSetup.job.state !== 'running') loadLocalSetup();
      }, 30000);
    }
  });
  $('localAiBtn').addEventListener('click', installLocalAi);
  $('localAiModel').addEventListener('change', () => renderAssistant());
  $('chatForm').addEventListener('submit', askAssistant);
  $('micBtn').addEventListener('click', toggleMic);
  $('chatReset').addEventListener('click', () => {
    api('/api/assistant/reset', {}).catch(() => {});
    $('chat').replaceChildren();
  });
  setInterval(renderControllerSince, 1000);
  watchRecordPanel();
  applyLanguage();
  connectEvents();
  api('/api/control').then((s) => {
    applyState(s);
    if (s.stations.length <= 1) $('addPanel').open = false;
  }).catch(() => {});
});
