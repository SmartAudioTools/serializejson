// Thread d'écriture : la sérialisation dépose des blocs, celui-ci les écrit,
// et l'appelant s'en va sans attendre le disque.
//
// Ce qui coûte, de loin, c'est l'ATTENTE du disque : sérialiser 105 Mo prend
// 210 ms, les écrire en prend 3500 dès qu'un cœur travaille à côté. Recouvrir
// les deux ne gagnerait donc presque rien — c'est de ne PLUS LES ATTENDRE que
// vient le gain, et dump rend la main en 223 ms au lieu de 3529.
//
// Les blocs déposés sont des malloc bruts, sans le moindre objet python : le
// thread écrit et libère sans jamais toucher au verrou global. C'est ce que
// permet l'écriture droit dans un descripteur, et c'est sa seule raison d'être.
//
// Rien n'est réservé d'avance. La file grandit au fil de la sérialisation et
// se vide au fil de l'écriture ; ce qui la borne n'est pas une part fixe de la
// mémoire mais un PLANCHER de disponibilité relu pendant le remplissage — tant
// qu'il reste au système plus que ce plancher, on prend.
//
// Le DISQUE, lui, est réservé d'un coup : la sérialisation finie, sa taille
// exacte est connue, et c'est le dernier instant où un manque de place peut
// encore être relevé comme une erreur de dump.
//
// PROPRIÉTÉ, et c'est ce qui commande tout le reste : un écrivain n'est JAMAIS
// détruit par son propre thread. Il le serait pendant que celui qui l'a lâché
// relâche encore son verrou, et le processus s'arrête net (constaté). Le
// thread ne fait que se signaler terminé ; la destruction a lieu plus tard, et
// toujours depuis le thread python — au prochain dump, ou dans l'attente.

// (inclus depuis fdwritestream.h, après serializejson.h dont il emprunte
// l'encodeur base64 : serializejson_b64_encode)

#ifndef RAPIDJSON_WriterThread_H_
#define RAPIDJSON_WriterThread_H_

#include <Python.h>
#include <algorithm>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <condition_variable>
#include <deque>
#include <functional>
#include <mutex>
#include <set>
#include <string>
#include <sys/types.h>
#include <thread>
#if defined(__SSE2__)
#include <emmintrin.h>
#endif

#ifdef _WIN32
#include <io.h>
#ifndef NOMINMAX
#define NOMINMAX  // la macro max de windows.h casse std::max
#endif
#include <windows.h>
#else
#include <fcntl.h>
#include <sys/statvfs.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

RAPIDJSON_NAMESPACE_BEGIN

// Ce qu'on laisse au système, jamais moins : 5 % de la mémoire totale, et au
// moins 2 Go dans l'absolu (sur une petite machine, 5 % ne protègent rien).
#define RAPIDJSON_PLANCHER_ABSOLU (size_t(2) << 30)
// La disponibilité est relue tous les 64 Mo déposés : 4,5 µs de lecture pour
// 64 Mo produits, c'est-à-dire rien, et assez serré pour ne pas dépasser le
// plancher entre deux contrôles.
#define RAPIDJSON_PAS_DE_CONTROLE (size_t(64) << 20)

// Ce qu'on laisse libre sur le DISQUE : 2 % de ce qui y reste, au plus 1 Go
// (au-delà on refuserait d'écrire alors qu'il y a la place) et au moins 16 Mo
// (en deçà la marge ne protège plus de rien).
#define RAPIDJSON_MARGE_DISQUE_MAX (size_t(1) << 30)
#define RAPIDJSON_MARGE_DISQUE_MIN (size_t(16) << 20)

// Un nombre de /proc/meminfo, en octets ; 0 si on ne sait pas le lire (autre
// système) — le frein est alors sans objet et la file n'est pas bornée.
inline size_t meminfo(const char* cle) {
    FILE* f = fopen("/proc/meminfo", "r");
    if (f == nullptr)
        return 0;
    // ligne à ligne : toutes les entrées ne finissent pas par « kB », un
    // format unique appliqué au fichier entier se décalerait sur les autres
    size_t longueur = strlen(cle);
    char ligne[256];
    unsigned long ko;
    size_t trouve = 0;
    while (fgets(ligne, sizeof ligne, f) != nullptr) {
        if (strncmp(ligne, cle, longueur) == 0
                && sscanf(ligne + longueur, "%lu", &ko) == 1) {
            trouve = (size_t) ko << 10;
            break;
        }
    }
    fclose(f);
    return trouve;
}

// Position du premier caractère à échapper en json (taille s'il n'y en a
// pas) : même prédicat que Writer::EscapeTranche (« " », « \ », <= 0x1F
// non signé), en lecture seule — c'est ce qui autorise le zéro-copie des
// blocs Echappe, dont ecritEchappe saute ainsi les plages propres.
inline size_t sjPremierEchappement(const char* str, size_t taille) {
    size_t k = 0;
#if defined(__SSE2__)
    const __m128i quote = _mm_set1_epi8('"');
    const __m128i backslash = _mm_set1_epi8('\\');
    const __m128i commande = _mm_set1_epi8(0x1F);
    while (k + 16 <= taille) {
        __m128i chunk = _mm_loadu_si128((const __m128i*) (str + k));
        __m128i hits = _mm_or_si128(
            _mm_or_si128(_mm_cmpeq_epi8(chunk, quote),
                         _mm_cmpeq_epi8(chunk, backslash)),
            _mm_cmpeq_epi8(_mm_min_epu8(chunk, commande), chunk));
        int masque = _mm_movemask_epi8(hits);
        if (masque)
            return k + (size_t) __builtin_ctz((unsigned) masque);
        k += 16;
    }
#endif
    for (; k < taille; k++) {
        const char c = str[k];
        if (c == '\\' || c == '"' || (unsigned char) c <= 0x1F)
            return k;
    }
    return taille;
}

// Forme échappée de l'octet — MÊME GRAPHIE que Writer::EchappeUn et
// sj_ref_append_escape (formes courtes \\ \" \t \n \r, le reste des
// commandes C0 en « \u00xx » minuscule) : l'identité à l'octet du document
// entre les deux voies est verrouillée par test. Rend le curseur avancé.
inline char* sjEchappeUn(char c, char* d) {
    static const char HEXA[] = "0123456789abcdef";
    const unsigned char u = (unsigned char) c;
    *d++ = '\\';
    switch (c) {
    case '\\': case '"': *d++ = c;   break;
    case '\t':           *d++ = 't'; break;
    case '\n':           *d++ = 'n'; break;
    case '\r':           *d++ = 'r'; break;
    default:
        *d++ = 'u';
        *d++ = '0';
        *d++ = '0';
        *d++ = HEXA[u >> 4];
        *d++ = HEXA[u & 0xF];
    }
    return d;
}

struct Bloc {
    char* data;
    size_t taille;
    // Brut : écrit tel quel. Base64 : encodé en écrivant, guillemets
    // compris. Echappe : échappé json en écrivant, guillemets EXCLUS —
    // l'appelant les pose autour du bloc. Compresse : compressé blosc2 en
    // écrivant — tag vide (voie bytes), émis « "<base64>","<étiquette>" »,
    // l'étiquette se CHOISIT là, selon que la trame gagne ou non, l'appelant
    // pose les crochets de la liste autour ; tag non vide (recette numpy),
    // seule la charge « "<base64>" » part, la décision est poussée dans la
    // FIFO `issues` pour le bloc Etiquette qui suit dans le flux.
    // Etiquette : écrit « "<tag>" » ou « "b64" » selon cette décision —
    // rien à compresser, data nul.
    enum Mode : char { Brut, Base64, Echappe, Compresse, Etiquette };
    Mode mode;
    // référence FORTE à l'objet python dont data est le tampon interne
    // (grand str remis en zéro-copie) : le thread, qui n'a pas le
    // verrou global, ne la relâche pas lui-même — il la range dans
    // enVol().aLiberer, vidée par le prochain point qui tient le GIL
    PyObject* ref;
    // où le bloc commence dans le fichier, en compte BRUT (Echappe compté
    // tel quel, Compresse compté ZÉRO) : l'ancre des expansions relevées
    // à l'écriture
    size_t posBrut;
    // Compresse seulement : la recette, figée au dépôt sous GIL — le
    // réglage global de threads peut changer derrière
    int clevel;
    int compcode;
    int16_t nthreads;
    // le reste de la recette (voie numpy — zéro-initialisé par les dépôts
    // bytes, qui ne nomment pas ces champs : recette historique typesize 1
    // sans filtre). `tag` sert aussi seul, au bloc Etiquette.
    Py_ssize_t typesize;
    Py_ssize_t diff_cols;
    int32_t blocksize;
    int shuffle;
    char tag[24];
    // Compresse seulement, sous le verrou de l'écrivain : l'avancement du
    // compresseur d'avance (voir boucleWorker). AFaire tant que personne ne
    // l'a pris ; EnCours pendant que le worker compresse (le fil ATTEND ce
    // bloc plutôt que de refaire le travail) ; Pret quand trame/csize sont
    // posés — le fil n'a plus qu'à émettre. Zéro-initialisés par les
    // dépôts, qui ne nomment pas ces champs.
    enum Etat : char { AFaire, EnCours, Pret };
    Etat etat;
    char* trame;                         // trame compressée, au fil de l'émettre
    int csize;
    size_t recul;    // octets déjà écrits que ce bloc écrase (voir recule)
    bool dernier;    // fin d'un maillon d'append (voir commenceMaillon)
};

// Ce que taille octets deviennent en base64, guillemets compris.
inline size_t tailleBase64(size_t taille) {
    return 4 * ((taille + 2) / 3) + 2;
}

class WriterThread;

// Les écrivains lâchés, ceux dont l'écriture continue après le retour de dump.
// Tout ce qui est partagé entre le thread d'écriture et le thread python passe
// par ce verrou-ci, qui ne meurt jamais — celui de l'écrivain, lui, disparaît
// avec lui.
struct EnVol {
    std::mutex m;
    std::condition_variable vide;
    std::deque<WriterThread*> liste;
    size_t nombre = 0;                   // pas encore posés sur le disque
    int err = 0;                         // errno du premier qui a raté
    // références rendues par les threads d'écriture (blocs zéro-copie
    // écrits), à relâcher sous GIL — voir WriterThread::libereRefs
    std::vector<PyObject*> aLiberer;
    // DAT-18 : documents dont l'index reste à ranger (voir rangeApres)
    std::multiset<std::string> index;
};

// Tenu par pointeur, jamais détruit : un enfant de fork en reçoit un NEUF
// (FIL-1) — celui du parent compte des écrivains dont les fils n'existent pas
// dans l'enfant, et son verrou a pu être pris au moment du fork ; l'ancien
// est abandonné, pas détruit.
inline EnVol*& enVolPtr() {
    static EnVol* e = new EnVol;
    return e;
}

inline EnVol& enVol() {
    return *enVolPtr();
}

// Forks traversés depuis le chargement : un écrivain plus ancien que le
// dernier est celui du parent (WriterThread::herite).
inline unsigned& forksVus() {
    static unsigned n = 0;
    return n;
}

inline void enVolApresFork() {
    enVolPtr() = new EnVol;
    forksVus() += 1;
}

class WriterThread {
public:

    // Le descripteur devient celui de l'écrivain dès qu'il est lâché : c'est
    // lui qui le refermera, l'appelant ayant depuis longtemps refermé le sien.
    // `fd_` vaut -1 pour un écrivain qui n'écrit RIEN : il ne porte alors
    // qu'une tâche de fin (rangeApres), et c'est ce qui permet de ranger
    // l'index d'un fichier rempli par appends hors du thread appelant, sans
    // avoir à rouvrir le document pour la forme.
    WriterThread(int fd_) {
        fd = fd_;
        err = 0;
        octets = 0;
        pousses = 0;
        depuisControle = 0;
#ifdef _WIN32
        debut = 0;
        // un CRT windows garde O_APPEND pour lui : _O_APPEND n'est posé par
        // aucune voie de la bibliothèque, un tube rend -1
        seRepositionne = fd >= 0 && _lseeki64(fd, 0, SEEK_CUR) >= 0;
#else
        // là où le document commence dans le fichier : ce n'est pas toujours
        // zéro (append se replace derrière le dernier maillon de la liste)
        off_t ou = fd < 0 ? -1 : lseek(fd, 0, SEEK_CUR);
        debut = ou < 0 ? 0 : ou;
        seRepositionne = ou >= 0 && !(fcntl(fd, F_GETFL) & O_APPEND);
#endif
        fini = false;
        pose = false;
        tue = false;
        forks = forksVus();
        th = std::thread(&WriterThread::boucle, this);
    }

    // Écrit ce qui reste, puis rend la main.
    ~WriterThread() { termine(); }

    // Ferme l'écrivain et rend son errno. À préférer au destructeur quand
    // l'erreur intéresse : la tâche de fin ne s'exécute qu'ici, si bien qu'un
    // `erreur()` lu avant la destruction ne verrait que les écritures.
    int termine() {
        {
            std::unique_lock<std::mutex> verrou(m);
            fini = true;
        }
        aBloc.notify_one();
        aTache.notify_one();
        if (th.joinable())
            th.join();
        if (worker.joinable())
            worker.join();
        return erreur();
    }

    // Ce qu'il reste à faire une fois le DERNIER octet posé, exécuté par le
    // thread d'écriture avant qu'il ne se signale terminé — ranger l'index du
    // document, aujourd'hui, et c'est tout son coût qui sort du retour de
    // dump. La tâche rend un errno, 0 si tout va bien, et n'est pas appelée si
    // l'écriture a déjà raté : un index sur un document tronqué vaut moins que
    // pas d'index. Elle ne doit toucher aucun objet python — comme les blocs,
    // et pour la même raison, elle tourne quand plus personne n'attend.
    // `document` : le chemin réel du document à indexer. Inscrit jusqu'à la
    // fin de la tâche : le voisin disparaît au renommage, AVANT ce rangement,
    // et un second dump vers la même cible doit encore attendre (DAT-18).
    void rangeApres(std::function<int()> tache, const std::string& document) {
        {
            std::unique_lock<std::mutex> verrou(enVol().m);
            enVol().index.insert(document);
        }
        std::unique_lock<std::mutex> verrou(m);
        apres = std::move(tache);
        indexe = document;
    }

    // Un index reste-t-il à ranger pour ce document ?
    static bool indexEnVol(const std::string& document) {
        std::unique_lock<std::mutex> verrou(enVol().m);
        return enVol().index.count(document) != 0;
    }

    // Hérité d'un fork : ses fils n'existent pas dans ce processus, le joindre
    // bloquerait à jamais (DAT-19). Il s'abandonne, sans être détruit.
    bool herite() const {
        return forks != forksVus();
    }

    // Ce qui reste en file ne sera pas écrit (DAT-20) : `ecrit` laisse passer
    // les blocs dès qu'une erreur est posée. Seul un write() déjà entamé
    // s'achève.
    void jette() { manque(ECANCELED); }

    // DAT-11 : le descripteur écrit dans `voisin_`, qui sera renommé sur
    // `cible_` le dernier octet posé (voir boucle). À donner avant de lâcher
    // l'écrivain ; le fil seul lit ces chemins ensuite.
    // `durable_` : fdatasync du voisin avant le renommage (intact même sur
    // coupure de courant), sinon le renommage seul (intact sur erreur)
    void remplaceApres(const std::string& voisin_, const std::string& cible_,
                       bool durable_) {
        std::unique_lock<std::mutex> verrou(m);
        voisin = voisin_;
        cible = cible_;
        durable = durable_;
    }

    // La sérialisation a échoué : le document déposé est incomplet, le voisin
    // sera jeté au lieu d'être renommé.
    void abandonne() {
        std::unique_lock<std::mutex> verrou(m);
        abandon = true;
    }

    // Prend possession du bloc : il sera libéré par le thread, une fois écrit.
    // `Base64` le fait ENCODER par le thread au moment de l'écrire, plutôt que
    // par la sérialisation qui le dépose — et c'est alors la trame compressée,
    // plus petite d'un quart, qui attend en mémoire. `Echappe` lui fait faire
    // le scan ET l'échappement json : le déposant n'a même pas lu le bloc.
    // `ref` non nul : data est le tampon INTERNE de cet objet python (grand
    // str), pris en zéro-copie — le bloc n'est pas libéré après
    // écriture, la référence est rangée pour le prochain point sous GIL.
    void pousse(char* data, size_t taille, Bloc::Mode mode = Bloc::Brut,
                PyObject* ref = nullptr) {
        if (herite())
            return;             // l'enfant d'un fork n'écrit pas [DAT-27]
        {
            std::unique_lock<std::mutex> verrou(m);
            file.push_back(Bloc{data, taille, mode, ref,
                                (size_t) debut + pousses});
            file.back().recul = recul;
            recul = 0;
            file.back().dernier = dernier;
            dernier = false;
            octets += taille;
        }
        aBloc.notify_one();
        depuisControle += taille;
        // Echappe est compté BRUT : la taille écrite (chaque échappement
        // grossit de 1 ou 5 octets) n'est pas connue d'avance, depose()
        // devient un PLANCHER. L'index de positions, seul consommateur
        // exact, se rattrape au rangement : le fil d'écriture relève chaque
        // expansion (voir boucle), et la tâche rangeApres — qui tourne dans
        // ce même fil, après le dernier bloc — corrige les entrées.
        // reservePlace peut sous-réserver d'autant, le contrôle d'espace
        // garde sa marge.
        pousses += mode == Bloc::Base64 ? tailleBase64(taille) : taille;
    }

    // Dépose un bytes/bytearray à COMPRESSER par le thread (Bloc::Compresse).
    // Compté ZÉRO dans `pousses` : la taille émise (trame en base64 si elle
    // gagne, source sinon, étiquette comprise) n'est connue qu'à l'écriture —
    // le fil la relève ENTIÈRE en delta, comme les expansions des blocs
    // Echappe, et l'index de positions s'en corrige au rangement.
    void pousseCompresse(char* data, size_t taille, PyObject* ref,
                         int clevel, int compcode, Py_ssize_t typesize = 1,
                         int shuffle = 0, int32_t blocksize = 0,
                         Py_ssize_t diff_cols = 0,
                         const char* tag = nullptr) {
        if (herite())
            return;             // l'enfant d'un fork n'écrit pas [DAT-27]
        {
            std::unique_lock<std::mutex> verrou(m);
            Bloc b{data, taille, Bloc::Compresse, ref,
                   (size_t) debut + pousses, clevel, compcode,
                   (int16_t) serializejson_blosc2_nthreads_global};
            b.typesize = typesize;
            b.shuffle = shuffle;
            b.blocksize = blocksize;
            b.diff_cols = diff_cols;
            if (tag != nullptr)
                memcpy(b.tag, tag, strlen(tag) + 1);
            file.push_back(b);
            // le pointeur reste valable dans la deque tant que le bloc n'est
            // pas sorti — et le fil ne sort jamais un bloc que le worker tient
            taches.push_back(&file.back());
            octets += taille;
        }
        // compresseur d'avance, lancé au premier bloc Compresse seulement :
        // un dump sans compression ne paie aucun thread. Un seul déposant
        // par écrivain — pas de course sur joinable().
        // FIL-2 : compresseur refusé (system_error) = pas d'avance, le fil
        // d'écriture compresse lui-même les blocs AFaire qu'il sort
        if (!worker.joinable()) {
            try {
                worker = std::thread(&WriterThread::boucleWorker, this);
            } catch (const std::exception&) {
            }
        }
        aBloc.notify_one();
        aTache.notify_one();
        depuisControle += taille;
    }

    // L'étiquette d'un bloc Compresse à étiquette SÉPARÉE (tag non vide,
    // recette numpy) : rien à compresser, compté ZÉRO comme la charge — le
    // fil écrira « "<tag>" » ou « "b64" » selon la décision qu'il a poussée
    // dans sa FIFO en émettant la charge, et relèvera le delta.
    void pousseEtiquette(const char* tag) {
        if (herite())
            return;             // l'enfant d'un fork n'écrit pas [DAT-27]
        {
            std::unique_lock<std::mutex> verrou(m);
            Bloc b{nullptr, 0, Bloc::Etiquette, nullptr,
                   (size_t) debut + pousses};
            memcpy(b.tag, tag, strlen(tag) + 1);
            file.push_back(b);
        }
        aBloc.notify_one();
    }

    // Position dans le FICHIER juste après le dernier octet déposé. `debut` est
    // lu du descripteur à la construction et `pousses` compte les octets une
    // fois ENCODÉS (base64 compris) : c'est ce qui permet à l'écrivain d'indexer
    // ce qu'il écrit sans jamais supposer où il écrit.
    size_t depose() const { return (size_t) debut + pousses; }

    // Le prochain bloc écrasera les `n` derniers octets déjà partis : le
    // crochet fermant d'une liste remplie par append, écrit derrière chaque
    // maillon. Une seule écriture porte « ,maillon] » : jamais de troncature,
    // le fichier reste complet jusqu'à elle. Ce bloc est toujours Brut : la
    // virgule est dans le tampon, vidé avant tout bloc d'un autre mode.
    void recule(size_t n) {
        recul = n;
        pousses -= n;
    }

    // Un maillon d'append est entier : compté parmi les écritures en vol
    // jusqu'à ce que le fil ait écrit le bloc qui le finit, pour que
    // wait_writes l'attende alors que l'écrivain, lui, reste en place.
    void commenceMaillon() {
        std::unique_lock<std::mutex> verrou(enVol().m);
        enVol().nombre += 1;
    }

    // À appeler avant puis après le vidage qui pousse le dernier bloc. Le
    // tampon s'était rempli pile : un bloc vide porte la marque.
    void marqueDernier(bool oui = true) { dernier = oui; }
    void finitMaillon() {
        if (dernier)
            pousse(nullptr, 0);
    }

    // Le maillon est posé, ou ne le sera jamais (échec en cours de route).
    static void poseMaillon() {
        {
            std::unique_lock<std::mutex> verrou(enVol().m);
            enVol().nombre -= 1;
        }
        enVol().vide.notify_all();
    }

    // recule() possible : ni tube, ni descripteur en O_APPEND (qui écrirait
    // en fin de fichier quoi qu'on fasse)
    bool reculable() const { return seRepositionne; }

    // Ce que les blocs Echappe ont ajouté au compte brut : (posBrut du bloc,
    // octets d'expansion), dans l'ordre du flux. Une position d'index p en
    // compte brut se corrige en ajoutant les expansions des blocs dont
    // posBrut < p — une borne d'entrée ne tombe jamais DANS un str, le
    // guillemet ouvrant la précède et le fermant vient derrière le bloc.
    // À lire depuis la tâche rangeApres ou après termine() SEULEMENT : le
    // vecteur n'appartient qu'au thread d'écriture.
    const std::vector<std::pair<size_t, size_t>>& expansions() const {
        return deltas;
    }

    // Réserve sur le disque la place du document. Appelé une fois, la
    // sérialisation FINIE : sa taille exacte est alors connue, si bien que le
    // manque de place devient une erreur de dump, relevée avant son retour, au
    // lieu d'une écriture qui rate quand plus personne n'est là pour
    // l'entendre.
    void reservePlace() {
#ifndef _WIN32
        size_t restant;
        {
            std::unique_lock<std::mutex> verrou(m);
            if (err != 0)
                return;              // déjà raté : la place n'y changera rien
            restant = octets;        // ce qui n'est pas encore sur le disque
        }
        // tube, socket, périphérique : ni place à compter ni à réserver (le
        // pipefs annonce f_bavail = 0, d'où un faux ENOSPC sur /dev/fd/N)
        struct stat st;
        if (fstat(fd, &st) == 0 && !S_ISREG(st.st_mode))
            return;
        struct statvfs fs;
        if (fstatvfs(fd, &fs) == 0) {
            size_t libre = (size_t) fs.f_bavail * (size_t) fs.f_frsize;
            size_t marge = libre / 50;
            if (marge > RAPIDJSON_MARGE_DISQUE_MAX)
                marge = RAPIDJSON_MARGE_DISQUE_MAX;
            else if (marge < RAPIDJSON_MARGE_DISQUE_MIN)
                marge = RAPIDJSON_MARGE_DISQUE_MIN;
            if (restant + marge > libre) {
                manque(ENOSPC);
                return;
            }
        }
#ifdef __linux__
        // fallocate(2), et NON posix_fallocate : quand le système de fichiers
        // ne sait pas réserver, celui-ci se rabat sur une réécriture des
        // octets du fichier — c'est-à-dire, ici, sur une course avec le thread
        // qui est en train de les écrire. Celui-là rend EOPNOTSUPP, et le
        // contrôle ci-dessus reste alors la seule garantie.
        if (pousses != 0 && fallocate(fd, 0, debut, (off_t) pousses) != 0
                && errno != EOPNOTSUPP && errno != ENOSYS
                && errno != EINVAL && errno != ESPIPE
                && errno != ENODEV)
            // « ne sait pas réserver » n'est pas un refus : seul un vrai refus
            // (plus de place, quota, taille maximale de fichier) en est un
            manque(errno);
#endif
#endif
    }

    // Freine la sérialisation quand la mémoire vive se raréfie. On attend que
    // la file soit retombée à la MOITIÉ de son poids, pas qu'un bloc parte :
    // sinon on repartirait pour se rebloquer au bloc suivant, et le frein
    // deviendrait une oscillation. Le verrou global est rendu pendant
    // l'attente, sans quoi une sérialisation qui freine gèlerait tous les
    // autres threads python.
    void freineSiBesoin() {
        if (depuisControle < RAPIDJSON_PAS_DE_CONTROLE || herite())
            return;
        depuisControle = 0;
        size_t dispo = meminfo("MemAvailable:");
        if (dispo == 0 || dispo > plancher())
            return;
        Py_BEGIN_ALLOW_THREADS
        std::unique_lock<std::mutex> verrou(m);
        size_t cible = octets / 2;
        while (octets > cible && err == 0)
            aVide.wait(verrou);
        Py_END_ALLOW_THREADS
    }

    // L'appelant s'en va : l'écrivain finit seul. Il n'est plus touché ensuite
    // — sa destruction viendra d'un balayage ultérieur, jamais de son thread.
    // `dejaVue` quand l'appelant a déjà relevé l'erreur en exception : sans
    // quoi la même serait relevée une seconde fois par la prochaine attente.
    void laisseFiler(bool dejaVue = false) {
        libereRefs();                    // appelé sous GIL : point de vidage
        {
            std::unique_lock<std::mutex> verrou(m);
            tue = dejaVue;
        }
        balaye();                        // avant de s'ajouter, pas après
        {
            std::unique_lock<std::mutex> verrou(enVol().m);
            enVol().liste.push_back(this);
            enVol().nombre += 1;
        }
        {
            std::unique_lock<std::mutex> verrou(m);
            fini = true;
        }
        aBloc.notify_one();
        aTache.notify_one();
    }

    // Attend que CET écrivain ait tout posé — l'écriture bloquante, celle que
    // demande qui veut savoir en sortant de dump que tout est sur le disque.
    void attends() {
        Py_BEGIN_ALLOW_THREADS
        {
            std::unique_lock<std::mutex> verrou(m);
            while (octets != 0 && err == 0)
                aVide.wait(verrou);
        }
        Py_END_ALLOW_THREADS
        libereRefs();
    }

    // Attend que toutes les écritures en vol soient posées sur le disque, et
    // rend l'errno de la première qui a raté (une seule fois : il est
    // consommé). Détruit au passage tout ce qui traînait.
    static int attendsToutes() {
        int err;
        Py_BEGIN_ALLOW_THREADS
        {
            std::unique_lock<std::mutex> verrou(enVol().m);
            while (enVol().nombre != 0)
                enVol().vide.wait(verrou);
            err = enVol().err;
            enVol().err = 0;
        }
        balaye();
        Py_END_ALLOW_THREADS
        libereRefs();
        return err;
    }

    // errno de la première écriture ratée, 0 sinon
    int erreur() const {
        if (herite())
            return ECANCELED;   // son verrou a pu être pris au moment du fork
        std::unique_lock<std::mutex> verrou(m);
        return err;
    }

    // Relâche les références des blocs zéro-copie déjà écrits. EXIGE le GIL.
    // Appelé partout où l'on repasse de toute façon sous GIL près des
    // écrivains : nouveau dump, écrivain lâché, attentes. Le DECREF se fait
    // hors du verrou partagé — il peut détruire l'objet.
    static void libereRefs() {
        std::vector<PyObject*> refs;
        {
            std::unique_lock<std::mutex> verrou(enVol().m);
            refs.swap(enVol().aLiberer);
        }
        for (size_t i = 0; i < refs.size(); ++i)
            Py_DECREF(refs[i]);
    }

private:

    // Détruit les écrivains dont le thread est sorti. La destruction joint le
    // thread, ce qui est immédiat puisqu'il a fini ; et elle a lieu hors du
    // verrou partagé, que le destructeur n'a pas à reprendre.
    static void balaye() {
        std::deque<WriterThread*> finis;
        {
            std::unique_lock<std::mutex> verrou(enVol().m);
            std::deque<WriterThread*>& liste = enVol().liste;
            for (size_t i = liste.size(); i > 0; --i) {
                WriterThread* e = liste[i - 1];
                if (e->pose) {
                    finis.push_back(e);
                    liste.erase(liste.begin() + (i - 1));
                }
            }
        }
        for (size_t i = 0; i < finis.size(); ++i)
            delete finis[i];
    }

    // Le disque a dit non : les blocs encore en file ne seront pas écrits,
    // `ecrit` les laissera passer sans s'acharner.
    void manque(int raison) {
        std::unique_lock<std::mutex> verrou(m);
        if (err == 0)
            err = raison;
    }

    // DAT-11 : le voisin sur le disque avant de prendre la place de la cible
    // — sans quoi une coupure peut laisser, sous le nom final, un fichier
    // renommé mais vide. Un descripteur qui ne sait pas se synchroniser
    // (EINVAL, ENOTSUP) n'est pas un refus.
    int synchronise() {
#ifdef _WIN32
        if (_commit(fd) != 0)
            return errno;
#else
#if defined(__APPLE__)
        int r = fsync(fd);
#else
        int r = fdatasync(fd);
#endif
        if (r != 0 && errno != EINVAL && errno != ENOTSUP)
            return errno;
#endif
        return 0;
    }

    static int renomme(const char* de, const char* vers) {
#ifdef _WIN32
        // rename() refuse une cible existante sous Windows
        if (!MoveFileExA(de, vers, MOVEFILE_REPLACE_EXISTING
                                   | MOVEFILE_WRITE_THROUGH))
            return EACCES;
        return 0;
#else
        return rename(de, vers) == 0 ? 0 : errno;
#endif
    }

    static void efface(const char* chemin) {
#ifdef _WIN32
        _unlink(chemin);
#else
        unlink(chemin);
#endif
    }

    // Calculé une fois : la mémoire totale ne bouge pas.
    static size_t plancher() {
        static const size_t valeur = std::max(meminfo("MemTotal:") / 20,
                                              RAPIDJSON_PLANCHER_ABSOLU);
        return valeur;
    }

    void boucle() {
        for (;;) {
            Bloc bloc;
            {
                std::unique_lock<std::mutex> verrou(m);
                while (file.empty() && !fini)
                    aBloc.wait(verrou);
                if (file.empty())        // plus rien à écrire, et c'est fini
                    break;
                // le worker tient ce bloc : sa trame arrive, l'attendre coûte
                // moins que la refaire — et le sortir sous lui est interdit
                while (file.front().mode == Bloc::Compresse
                       && file.front().etat == Bloc::EnCours)
                    aPret.wait(verrou);
                if (file.front().mode == Bloc::Compresse) {
                    if (file.front().etat == Bloc::Pret) {
                        prets -= 1;      // une place d'avance se libère
                    } else if (!taches.empty()
                               && taches.front() == &file.front()) {
                        // AFaire : le fil le prend, le worker ne doit plus
                        // le voir — il compressera le suivant à la place
                        taches.pop_front();
                    }
                }
                bloc = file.front();
                file.pop_front();
            }
            if (bloc.mode == Bloc::Compresse)
                // place libérée ou tâche ôtée : le worker re-vérifie tout —
                // un réveil pour rien est sans effet, un réveil manqué gèle
                aTache.notify_one();
            int rate;
            if (bloc.mode == Bloc::Base64) {
                rate = ecritBase64(bloc.data, bloc.taille);
            } else if (bloc.mode == Bloc::Echappe) {
                size_t expansion = 0;
                rate = ecritEchappe(bloc.data, bloc.taille, expansion);
                // relevé pour le rangement de l'index (voir expansions()) ;
                // blocs écrits dans l'ordre du flux → posBrut croît, la
                // recherche binaire du rangement s'en sert
                if (expansion != 0)
                    deltas.push_back({bloc.posBrut, expansion});
            } else if (bloc.mode == Bloc::Compresse) {
                size_t emis = 0;
                rate = ecritCompresse(bloc, emis);
                // compté ZÉRO au dépôt : la taille émise entière est le delta
                deltas.push_back({bloc.posBrut, emis});
            } else if (bloc.mode == Bloc::Etiquette) {
                // la décision poussée par l'émission de la charge — même
                // fil, même ordre de flux : une simple FIFO suffit
                const bool gagne = !issues.empty() && issues.front();
                if (!issues.empty())
                    issues.pop_front();
                const char* tag = gagne ? bloc.tag : "b64";
                const size_t n = strlen(tag);
                char sortie[26];
                sortie[0] = '"';
                memcpy(sortie + 1, tag, n);
                sortie[n + 1] = '"';
                rate = ecrit(sortie, n + 2);
                deltas.push_back({bloc.posBrut, n + 2});
            } else {
                rate = bloc.recul ? replace(bloc.recul) : 0;
                if (rate == 0)
                    rate = ecrit(bloc.data, bloc.taille);
            }
            if (bloc.ref != nullptr) {
                // tampon interne d'un objet python : rien à libérer ici, la
                // référence part vers le prochain point qui tient le GIL
                std::unique_lock<std::mutex> verrou(enVol().m);
                enVol().aLiberer.push_back(bloc.ref);
            } else {
                free(bloc.data);
            }
            {
                std::unique_lock<std::mutex> verrou(m);
                octets -= bloc.taille;
                if (rate && err == 0)
                    err = rate;
            }
            aVide.notify_all();          // le frein attend cette descente
            if (bloc.dernier)
                poseMaillon();
        }
        // DAT-11 : le document est parti dans un voisin du même dossier ; il ne
        // remplace la cible qu'entier ET sur le disque (fdatasync avant
        // rename), et AVANT la tâche de fin — l'index se range sur le nom
        // final. Écriture ratée ou dump abandonné : le voisin est jeté, la
        // cible n'a jamais été touchée.
        if (!voisin.empty()) {
            bool jette;
            {
                std::unique_lock<std::mutex> verrou(m);
                jette = abandon || err != 0;
            }
            if (!jette) {
                int rate = durable ? synchronise() : 0;
                if (rate == 0)
                    rate = renomme(voisin.c_str(), cible.c_str());
                if (rate != 0) {
                    manque(rate);
                    jette = true;
                }
            }
            if (jette)
                efface(voisin.c_str());
        }
        std::function<int()> tache;
        std::string document;
        {
            std::unique_lock<std::mutex> verrou(m);
            tache.swap(apres);
            document.swap(indexe);
        }
        const bool inscrit = bool(tache);
        if (tache && erreur() == 0) {
            // FIL-2 : la tâche de fin (rangement d'index) alloue ; un
            // bad_alloc ici appelait std::terminate depuis le fil
            int rate;
            try {
                rate = tache();
            } catch (const std::exception&) {
                rate = ENOMEM;
            }
            if (rate)
                manque(rate);
        }
        if (inscrit) {
            std::unique_lock<std::mutex> verrou(enVol().m);
            const auto place = enVol().index.find(document);
            if (place != enVol().index.end())
                enVol().index.erase(place);
        }
        if (cctx != nullptr) {
            sj_blosc2_free_ctx(cctx);
            cctx = nullptr;
        }
        signalePose();
    }

    // Le compresseur d'avance : compresse les blocs Compresse encore en
    // file PENDANT que le fil écrit ceux qui les précèdent — la compression
    // recouvre l'écriture au lieu de la suspendre. Il travaille sur les
    // blocs EN PLACE dans la deque (les pointeurs y restent stables, et le
    // fil ne sort jamais un bloc EnCours) et s'interdit plus de deux trames
    // prêtes en attente : c'est ce qui borne la mémoire — au pire deux
    // trames posées plus une en cours. Contexte blosc2 à lui, même
    // discipline de clé que le fil : trames identiques à l'octet.
    void boucleWorker() {
        blosc2_context* ctx = nullptr;
        SjCctxKey cle;
        for (;;) {
            Bloc* b;
            Bloc tache;
            {
                std::unique_lock<std::mutex> verrou(m);
                while ((taches.empty() || prets >= 2)
                       && !(fini && taches.empty()))
                    aTache.wait(verrou);
                if (taches.empty())      // plus de tâches, et c'est fini
                    break;
                b = taches.front();
                taches.pop_front();
                b->etat = Bloc::EnCours;
                tache = *b;              // les champs sources sont figés
            }
            char* trame;
            int csize;
            compresseBloc(tache, ctx, cle, trame, csize);
            {
                std::unique_lock<std::mutex> verrou(m);
                b->trame = trame;
                b->csize = csize;
                b->etat = Bloc::Pret;
                prets += 1;
            }
            aPret.notify_one();
        }
        if (ctx != nullptr)
            sj_blosc2_free_ctx(ctx);
    }

    // Tout est sur le disque. Ni destruction ni verrou propre au-delà d'ici :
    // seul le verrou partagé, qui survit à l'objet.
    void signalePose() {
        int mien;
        bool lache;
        {
            std::unique_lock<std::mutex> verrou(m);
            mien = tue ? 0 : err;
        }
        {
            std::unique_lock<std::mutex> verrou(enVol().m);
            lache = !enVol().liste.empty()
                    && std::find(enVol().liste.begin(), enVol().liste.end(),
                                 this) != enVol().liste.end();
            if (!lache)
                return;                  // l'appelant attend : il fera le reste
            if (mien && enVol().err == 0)
                enVol().err = mien;
            enVol().nombre -= 1;
            pose = true;
            if (fd >= 0) {
#ifdef _WIN32
                _close(fd);
#else
                close(fd);
#endif
            }
        }
        enVol().vide.notify_all();
    }

    // Encode et écrit d'un même mouvement, par morceaux : un seul tampon de
    // 64 Ko, quelle que soit la taille de la trame. Les coupures tombent sur
    // des multiples de 3 octets source pour que le padding ne vienne qu'à la
    // toute fin, et les guillemets voyagent dans le tampon plutôt que dans
    // deux écritures d'un octet.
    int ecritBase64(const char* data, size_t taille) {
        const unsigned char* src = (const unsigned char*) data;
        char tampon[65536];
        const size_t parPasse = (sizeof tampon / 4 - 1) * 3;   // -1 : le guillemet
        char* curseur = tampon;
        *curseur++ = '\"';
        for (;;) {
            size_t prend = taille < parPasse ? taille : parPasse;
            curseur = serializejson_b64_encode(src, prend, curseur);
            src += prend;
            taille -= prend;
            if (taille == 0)
                *curseur++ = '\"';
            int rate = ecrit(tampon, (size_t) (curseur - tampon));
            if (rate || taille == 0)
                return rate;
            curseur = tampon;
        }
    }

    // La moitié COMPRESSION, partagée entre le fil et le compresseur
    // d'avance : chacun passe SON contexte blosc2 et sa clé, recréés quand
    // la recette ou la taille change (memcmp de clé, comme le cache global
    // de la voie synchrone). Même clé ⇒ même trame, quel que soit le thread
    // qui compresse : c'est le déterminisme du cache par taille d'entrée.
    // Rend trame=nullptr ou csize<=0 en cas d'échec — l'émission se replie.
    static void compresseBloc(const Bloc& bloc, blosc2_context*& ctx,
                              SjCctxKey& ctxCle, char*& trame, int& csize) {
        csize = -1;
        const size_t destsize = bloc.taille + BLOSC2_MAX_OVERHEAD;
        if ((trame = (char*) malloc(destsize)) == nullptr)
            return;
        SjPreDiff pre_cfg;
        blosc2_prefilter_params preparams;
        blosc2_cparams cparams = sj_differe_cparams(
            bloc.compcode, bloc.clevel, bloc.typesize, bloc.shuffle,
            bloc.blocksize, bloc.diff_cols, bloc.nthreads, &preparams,
            &pre_cfg);
        if (bloc.diff_cols > 0) {
            // contexte à préfiltre : il pointe la pile de CET appel — créé
            // et détruit ici, jamais mis en réserve (même règle que le cache
            // global de la voie synchrone)
            blosc2_context* local = sj_blosc2_create_cctx(cparams);
            if (local != nullptr) {
                csize = sj_blosc2_compress_ctx(local, bloc.data,
                                               (int32_t) bloc.taille, trame,
                                               (int32_t) destsize);
                sj_blosc2_free_ctx(local);
            }
            return;
        }
        SjCctxKey cle = sj_cctx_key(cparams, (int32_t) bloc.taille);
        if (ctx != nullptr && memcmp(&cle, &ctxCle, sizeof cle) != 0) {
            sj_blosc2_free_ctx(ctx);
            ctx = nullptr;
        }
        if (ctx == nullptr) {
            ctx = sj_blosc2_create_cctx(cparams);
            ctxCle = cle;
        }
        if (ctx != nullptr)
            csize = sj_blosc2_compress_ctx(ctx, bloc.data,
                                           (int32_t) bloc.taille, trame,
                                           (int32_t) destsize);
    }

    // La moitié ÉMISSION — et c'est ICI que l'étiquette se choisit : la
    // trame ne part que si elle est PLUS PETITE que la source (le critère
    // strict du greffon), sinon la source part en base64 sous « b64 » ; un
    // échec de compression se replie de même, en silence — le document
    // reste valide, seulement moins compact. Étiquette en ligne pour la voie
    // bytes (tag vide) ; étiquette SÉPARÉE pour la recette numpy : seule la
    // charge part, la décision rejoint la FIFO pour le bloc Etiquette qui
    // suit dans le flux. `emis` rend la taille réellement écrite. Libère la
    // trame.
    int emetCompresse(const Bloc& bloc, char* trame, int csize,
                      size_t& emis) {
        int rate;
        const bool gagne = csize > 0 && (size_t) csize < bloc.taille;
        if (gagne) {
            emis = tailleBase64((size_t) csize);
            rate = ecritBase64(trame, (size_t) csize);
        } else {
            emis = tailleBase64(bloc.taille);
            rate = ecritBase64(bloc.data, bloc.taille);
        }
        if (bloc.tag[0] != '\0') {
            issues.push_back(gagne);
        } else if (rate == 0) {
            if (gagne) {
                rate = ecrit(",\"b64_blosc2\"", 13);
                emis += 13;
            } else {
                rate = ecrit(",\"b64\"", 6);
                emis += 6;
            }
        }
        free(trame);
        return rate;
    }

    // Bloc compressé d'avance : émettre la trame posée. Sinon, compresser
    // dans le fil (bloc réclamé AFaire — le worker est occupé plus loin,
    // ou n'existe pas) puis émettre, contexte du fil.
    int ecritCompresse(const Bloc& bloc, size_t& emis) {
        if (bloc.etat == Bloc::Pret)
            return emetCompresse(bloc, bloc.trame, bloc.csize, emis);
        char* trame;
        int csize;
        compresseBloc(bloc, cctx, cctxCle, trame, csize);
        return emetCompresse(bloc, trame, csize, emis);
    }

    // Échappe et écrit d'un même mouvement : le str n'a même pas été LU par
    // la sérialisation (voir FdWriteStream::RawPyStrPropre, voie entière) —
    // son immuabilité et la référence forte du bloc figent le tampon, le fil
    // d'écriture peut donc faire le scan à sa place. Les plages propres qui
    // rempliraient le tampon partent DROIT du tampon source (zéro-copie) ;
    // le reste — plages courtes, échappements — s'y regroupe pour ne pas
    // dégénérer en write() de quelques octets. `expansion` s'accroît de ce
    // que les échappements ajoutent au compte brut (1 ou 5 octets chacun) :
    // c'est la matière du rangement d'index (voir expansions()).
    int ecritEchappe(const char* data, size_t taille, size_t& expansion) {
        char tampon[65536];
        char* curseur = tampon;
        char* const fin = tampon + sizeof tampon;
        size_t k = 0;
        int rate;
        while (k < taille) {
            size_t propre = sjPremierEchappement(data + k, taille - k);
            if (propre >= sizeof tampon) {
                if (curseur != tampon) {
                    if ((rate = ecrit(tampon, (size_t) (curseur - tampon))))
                        return rate;
                    curseur = tampon;
                }
                if ((rate = ecrit(data + k, propre)))
                    return rate;
                k += propre;
            } else {
                while (propre != 0) {
                    size_t prend = propre < (size_t) (fin - curseur)
                                       ? propre
                                       : (size_t) (fin - curseur);
                    memcpy(curseur, data + k, prend);
                    curseur += prend;
                    k += prend;
                    propre -= prend;
                    if (curseur == fin) {
                        if ((rate = ecrit(tampon, sizeof tampon)))
                            return rate;
                        curseur = tampon;
                    }
                }
            }
            if (k < taille) {            // data[k] est à échapper
                if (fin - curseur < 6) {
                    if ((rate = ecrit(tampon, (size_t) (curseur - tampon))))
                        return rate;
                    curseur = tampon;
                }
                char* avant = curseur;
                curseur = sjEchappeUn(data[k], curseur);
                expansion += (size_t) (curseur - avant) - 1;
                k++;
            }
        }
        if (curseur != tampon)
            return ecrit(tampon, (size_t) (curseur - tampon));
        return 0;
    }

    // write() peut n'en prendre qu'une partie, et être interrompu par un signal
    int ecrit(const char* data, size_t taille) {
        if (erreur())
            return 0;                    // déjà raté : on ne s'acharne pas
        while (taille) {
#ifdef _WIN32
            int ecrits = _write(fd, data, (unsigned int) taille);
#else
            ssize_t ecrits = write(fd, data, taille);
#endif
            if (ecrits < 0) {
                if (errno == EINTR)
                    continue;
                return errno;
            }
            data += ecrits;
            taille -= (size_t) ecrits;
            if (taille && erreur())
                return 0;                // jeté entre deux write() (DAT-20)
        }
        return 0;
    }

    // Se replace devant les `n` derniers octets écrits (voir recule)
    int replace(size_t n) {
        if (erreur())
            return 0;
#ifdef _WIN32
        return _lseeki64(fd, -(__int64) n, SEEK_CUR) < 0 ? errno : 0;
#else
        return lseek(fd, -(off_t) n, SEEK_CUR) < 0 ? errno : 0;
#endif
    }

    int fd;
    unsigned forks;                      // forksVus() au lancement des fils
    int err;                             // sous m
    off_t debut;                         // où le document commence
    bool seRepositionne;                 // voir reculable
    size_t recul = 0;                    // au déposant seul : voir recule
    bool dernier = false;                // au déposant seul : marqueDernier
    size_t octets;                       // poids de la file, sous m
    size_t pousses;                      // tout ce qui a été déposé
    size_t depuisControle;               // au déposant seul : pas de verrou
    bool fini;                           // sous m
    bool pose;                           // sous enVol().m
    bool tue;                            // erreur déjà relevée, sous m
    std::deque<Bloc> file;               // sous m
    // blocs Compresse pas encore pris, dans l'ordre du flux — sous m ; des
    // pointeurs DANS file, stables tant que le bloc n'en est pas sorti
    std::deque<Bloc*> taches;
    int prets = 0;                       // trames prêtes non écrites, sous m
    // expansions des blocs Echappe et Compresse écrits — au thread seul
    std::vector<std::pair<size_t, size_t>> deltas;
    // décisions trame/brut des charges à étiquette séparée, dans l'ordre
    // d'émission, consommées par les blocs Etiquette — au thread seul
    std::deque<bool> issues;
    // contexte blosc2 des blocs Compresse compressés par le FIL — à lui
    // seul, libéré en fin de boucle ; cctxCle dit la recette qu'il incarne.
    // Le compresseur d'avance a le sien, local à boucleWorker.
    blosc2_context* cctx = nullptr;
    SjCctxKey cctxCle;
    std::function<int()> apres;          // à faire le dernier octet posé, sous m
    std::string indexe;                  // document de cette tâche, sous m
    std::string voisin;                  // DAT-11 : fichier écrit, à renommer
    std::string cible;                   //          sur celui-ci (sous m)
    bool abandon = false;                // sérialisation ratée, sous m
    bool durable = false;                // fdatasync avant rename, sous m
    mutable std::mutex m;
    std::condition_variable aBloc;       // un bloc à écrire
    std::condition_variable aVide;       // la file s'est allégée
    std::condition_variable aTache;      // au worker : une tâche, ou une place
    std::condition_variable aPret;       // au fil : la trame du front est posée
    std::thread th;
    std::thread worker;                  // compresseur d'avance, lancé au
                                         // premier pousseCompresse seulement
};

RAPIDJSON_NAMESPACE_END

#endif // RAPIDJSON_WriterThread_H_
