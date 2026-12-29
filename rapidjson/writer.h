// Tencent is pleased to support the open source community by making RapidJSON available.
// 
// Copyright (C) 2015 THL A29 Limited, a Tencent company, and Milo Yip.
//
// Licensed under the MIT License (the "License"); you may not use this file except
// in compliance with the License. You may obtain a copy of the License at
//
// http://opensource.org/licenses/MIT
//
// Unless required by applicable law or agreed to in writing, software distributed 
// under the License is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR 
// CONDITIONS OF ANY KIND, either express or implied. See the License for the 
// specific language governing permissions and limitations under the License.

#ifndef RAPIDJSON_WRITER_H_
#define RAPIDJSON_WRITER_H_

#include "serializejson.h"
#include "stream.h"
#include "indexscan.h"
#include "internal/clzll.h"
#include "internal/meta.h"
#include "internal/stack.h"
#include "internal/strfunc.h"
#include "internal/dtoa.h"
#include "internal/itoa.h"

//#include "stringbuffer.h"
#include <new>      // placement new

#if defined(RAPIDJSON_SIMD) && defined(_MSC_VER)
#include <intrin.h>
#pragma intrinsic(_BitScanForward)
#endif
#ifdef RAPIDJSON_SSE42
#include <nmmintrin.h>
#elif defined(RAPIDJSON_SSE2)
#include <emmintrin.h>
#elif defined(RAPIDJSON_NEON)
#include <arm_neon.h>
#endif

#ifdef __clang__
RAPIDJSON_DIAG_PUSH
RAPIDJSON_DIAG_OFF(padded)
RAPIDJSON_DIAG_OFF(unreachable-code)
RAPIDJSON_DIAG_OFF(c++98-compat)
#elif defined(_MSC_VER)
RAPIDJSON_DIAG_PUSH
RAPIDJSON_DIAG_OFF(4127) // conditional expression is constant
#endif

RAPIDJSON_NAMESPACE_BEGIN

///////////////////////////////////////////////////////////////////////////////
// WriteFlag

/*! \def RAPIDJSON_WRITE_DEFAULT_FLAGS 
    \ingroup RAPIDJSON_CONFIG
    \brief User-defined kWriteDefaultFlags definition.

    User can define this as any \c WriteFlag combinations.
*/
#ifndef RAPIDJSON_WRITE_DEFAULT_FLAGS
#define RAPIDJSON_WRITE_DEFAULT_FLAGS kWriteNoFlags
#endif

//! Combination of writeFlags
enum WriteFlag {
    kWriteNoFlags = 0,              //!< No flags are set.
    kWriteValidateEncodingFlag = 1, //!< Validate encoding of JSON strings.
    kWriteNanAndInfFlag = 2,        //!< Allow writing of Infinity, -Infinity and NaN.
    kWriteDefaultFlags = RAPIDJSON_WRITE_DEFAULT_FLAGS  //!< Default write flags. Can be customized by defining RAPIDJSON_WRITE_DEFAULT_FLAGS
};

//! JSON writer
/*! Writer implements the concept Handler.
    It generates JSON text by events to an output os.

    User may programmatically calls the functions of a writer to generate JSON text.

    On the other side, a writer can also be passed to objects that generates events, 

    for example Reader::Parse() and Document::Accept().

    \tparam OutputStream Type of output stream.
    \tparam SourceEncoding Encoding of source string.
    \tparam TargetEncoding Encoding of output stream.
    \tparam StackAllocator Type of allocator for allocating memory of stack.
    \note implements Handler concept
*/
template<typename OutputStream, typename SourceEncoding = UTF8<>, typename TargetEncoding = UTF8<>, typename StackAllocator = CrtAllocator, unsigned writeFlags = kWriteDefaultFlags>
class Writer {
public:
    typedef typename SourceEncoding::Ch Ch;

    static const int kDefaultMaxDecimalPlaces = 324;

    //! Constructor
    /*! \param os Output stream.
        \param stackAllocator User supplied allocator. If it is null, it will create a private one.
        \param levelDepth Initial capacity of stack.
    */
    explicit
    Writer(OutputStream& os, StackAllocator* stackAllocator = 0, size_t levelDepth = kDefaultLevelDepth) : 
        os_(&os), level_stack_(stackAllocator, levelDepth * sizeof(Level)), maxDecimalPlaces_(kDefaultMaxDecimalPlaces), hasRoot_(false) {}

    explicit
    Writer(StackAllocator* allocator = 0, size_t levelDepth = kDefaultLevelDepth) :
        os_(0), level_stack_(allocator, levelDepth * sizeof(Level)), maxDecimalPlaces_(kDefaultMaxDecimalPlaces), hasRoot_(false) {}

#if RAPIDJSON_HAS_CXX11_RVALUE_REFS
    Writer(Writer&& rhs) :
        os_(rhs.os_), level_stack_(std::move(rhs.level_stack_)), maxDecimalPlaces_(rhs.maxDecimalPlaces_), hasRoot_(rhs.hasRoot_) {
        rhs.os_ = 0;
    }
#endif

    //! Reset the writer with a new stream.
    /*!
        This function reset the writer with a new stream and default settings,
        in order to make a Writer object reusable for output multiple JSONs.

        \param os New output stream.
        \code
        Writer<OutputStream> writer(os1);
        writer.StartObject();
        // ...
        writer.EndObject();

        writer.Reset(os2);
        writer.StartObject();
        // ...
        writer.EndObject();
        \endcode
    */
    void Reset(OutputStream& os) {
        os_ = &os;
        hasRoot_ = false;
        level_stack_.Clear();
    }

    //! Checks whether the output is a complete JSON.
    /*!
        A complete JSON has a complete root object or array.
    */
    bool IsComplete() const {
        return hasRoot_ && level_stack_.Empty();
    }

    int GetMaxDecimalPlaces() const {
        return maxDecimalPlaces_;
    }

    //! Sets the maximum number of decimal places for double output.
    /*!
        This setting truncates the output with specified number of decimal places.

        For example, 

        \code
        writer.SetMaxDecimalPlaces(3);
        writer.StartArray();
        writer.Double(0.12345);                 // "0.123"
        writer.Double(0.0001);                  // "0.0"
        writer.Double(1.234567890123456e30);    // "1.234567890123456e30" (do not truncate significand for positive exponent)
        writer.Double(1.23e-4);                 // "0.0"                  (do truncate significand for negative exponent)
        writer.EndArray();
        \endcode

        The default setting does not truncate any decimal places. You can restore to this setting by calling
        \code
        writer.SetMaxDecimalPlaces(Writer::kDefaultMaxDecimalPlaces);
        \endcode
    */
    void SetMaxDecimalPlaces(int maxDecimalPlaces) {
        maxDecimalPlaces_ = maxDecimalPlaces;
    }

    /*!@name Implementation of Handler
        \see Handler
    */
    //@{

    bool Null(){ 
        Prefix();   
        os_->RawValue("null",4);
        return true; 
    }
    
    bool Bool(bool b){
        Prefix(); 
        if (b) {
            os_->RawValue("true",4);
        }
        else {
            os_->RawValue("false",5);
        }
        return true;
    }
        
    bool Int(int i){
        Prefix(); 
        os_->bufferCursor = internal::i32toa(i, os_->Reserve(11));
        return true;
    }    

    bool Uint(unsigned u){
        Prefix(); 
        os_->bufferCursor = internal::u32toa(u, os_->Reserve(10));
        return true;
    }
    
    bool Int64(int64_t i64)     { 
        Prefix(); 
        os_->bufferCursor = internal::i64toa(i64, os_->Reserve(21));
        return true;
    }
    
    bool Uint64(uint64_t u64)   { 
        Prefix(); 
        os_->bufferCursor = internal::u64toa(u64, os_->Reserve(20));
        return true;    
    }
    
    bool Double(double d)       { 
        Prefix(); 
        if (internal::Double(d).IsNanOrInf()) {
            if (!(writeFlags & kWriteNanAndInfFlag))
                return false;
            if (internal::Double(d).IsNan()) {
                os_->RawValue("NaN",3);
                return true;
            }
            if (internal::Double(d).Sign()) {
                os_->RawValue("-Infinity",9);
            }
            else {
                os_->RawValue("Infinity",8);
            }
            return true;
        }
        os_->bufferCursor = internal::dtoa(d,  os_->Reserve(25), maxDecimalPlaces_);
        return true;    
    }
	
    bool String(const Ch* str, SizeType length) {
        Prefix();
		os_->Put('"');
        Escape(str, length);
		os_->Put('"');
		return true ;
    }

    bool StartObject() {
        Prefix();
        new (level_stack_.template Push<Level>()) Level(false);
        return WriteStartObject();
    }

    bool Key(const Ch* str, SizeType length) { return String(str, length); }

    bool EndObject() {
        level_stack_.template Pop<Level>(1);
        return WriteEndObject();
    }

    bool StartArray() {
        Prefix();
        new (level_stack_.template Push<Level>()) Level(true);
        return WriteStartArray();
    }

    bool EndArray() {
        level_stack_.template Pop<Level>(1);
        return WriteEndArray();
    }
    //@}

    /*! @name Convenience extensions */
    //@{

    //! Simpler but slower overload.
    bool String(const Ch* const& str) { return String(str, internal::StrLen(str)); }
    bool Key(const Ch* const& str) { return Key(str, internal::StrLen(str)); }
    
    //@}

    //! Write a raw JSON value.
    /*!
        For user to write a stringified JSON as a value.

        \param json A well-formed JSON value. It should not contain null character within [0, length - 1] range.
        \param length Length of the json.
        \param type Type of the root of json.
    */
    // fork serializejson : acces direct au flux et comptabilite pour les
    // ecritures en masse (listes de nombres converties en parallele) qui
    // contournent Prefix()/PrettyPrefix()
    OutputStream& Os() { return *os_; }

    //! Fait relever à l'écrivain les bornes de chaque conteneur qu'il écrit.
    //! Réservé aux flux dont les octets tombent tels quels dans un fichier :
    //! ailleurs, les positions relevées ne désigneraient rien.
    void SetIndex(SjIndexEcriture* index) { index_ = index; }

    void AnnounceArrayValues(size_t n) {
        if (level_stack_.GetSize() != 0)
            level_stack_.template Top<Level>()->valueCount += n;
    }

    bool RawValue(const Ch* json, size_t length) {
        Prefix();
        os_->RawValue(json,length);
        return true;
    }
    
    bool RawString_(PyObject* object) {
        Prefix();
        os_->RawString(((RawString*) object)->value);
        return true;
    }

    //! String() qui connaît l'OBJET python porteur du tampon : un flux vers
    //! fichier peut alors remettre un grand str en zéro-copie à son thread
    //! d'écriture (voir FdWriteStream::RawPyStrPropre, qui écrit alors le
    //! guillemet ouvrant) — EN ENTIER, échappement compris. L'index de
    //! positions ne s'y oppose plus : ses entrées, en compte brut, sont
    //! corrigées des expansions relevées par le fil d'écriture
    //! (WriterThread::expansions) — au rangement pour un dump, à la
    //! fermeture de l'écrivain pour les maillons d'un append
    //! (sj_append_ferme). Les autres flux rendent false : voie normale.
    bool PyString_(PyObject* object, const Ch* str, SizeType length) {
        Prefix();
        if (!os_->RawPyStrPropre(object, str, (size_t) length)) {
            os_->Put('"');
            Escape(str, length);
        }
        os_->Put('"');
        return true;
    }

    bool RawBytes_(PyObject* object) {
        Prefix();
        os_->RawBytes(((RawBytes*) object)->value);
        return true;
    }
    
    bool RawBytesToPutInQuotes_(PyObject* object) {
        Prefix();
        os_->RawBytesToPutInQuotes(((RawBytesToPutInQuotes*) object)-> value);
        return true;
    }

    bool RawBytesToBase64_(PyObject* object) {
        Prefix();
        os_->RawBytesToBase64(((RawBytesToBase64*) object)-> value);
        return true;
    }

    bool BloscToBase64_(PyObject* object) {
        Prefix();
        BloscToBase64* blosc = (BloscToBase64*) object;
        // la trame compressée nous appartient : le flux peut la PRENDRE et en
        // faire faire le base64 par son thread d'écriture. S'il la prend, il
        // la libérera lui-même (le dealloc laisse passer un data nul).
        if (os_->RawDataToBase64Owned(blosc->data, (size_t) blosc->size))
            blosc->data = nullptr;
        else
            os_->RawDataToBase64((const unsigned char*) blosc->data,
                                 (size_t) blosc->size);
        return true;
    }

    bool BloscDiffere_(PyObject* object) {
        Prefix();
        return BloscDiffereEcrit(object);
    }

    bool EtiquetteDiffere_(PyObject* object) {
        Prefix();
        return EtiquetteDiffereEcrit(object);
    }


    // enveloppe complète d'un petit bytes/bytearray en UN passage :
    // {"__class__":"bytes","__new__":...} — mêmes octets que la suite
    // StartObject/Key/String/EndObject, sans leur coût par appel (mesuré :
    // les 7 appels d'écrivain pesaient ~0,6 µs par objet)
    //! tête d'enveloppe « {"__class__":"<cls>","<key>" » écrite d'un bloc :
    //! le niveau objet est empilé avec TROIS jetons déjà comptés, si bien
    //! que le Prefix de la VALEUR qui suit émet le « : » et que EndObject()
    //! referme normalement. cls et key : littéraux ascii sans échappement
    bool EnvelopeHead(const char* cls, size_t cls_length,
                      const char* key, size_t key_length) {
        Prefix();
        OuvreIndex();          // l'accolade est écrite ici, pas par
        AttendIndex(key, key_length);        // WriteStartObject, et la clé
        // « {"__class__":"<cls>","<key>" » en UNE réservation : cls et key
        // sont des littéraux ascii sans échappement, la longueur totale est
        // connue d'avance
        {
            char* d = os_->Reserve(14 + cls_length + 3 + key_length + 1);
            memcpy(d, "{\"__class__\":\"", 14); d += 14;
            memcpy(d, cls, cls_length); d += cls_length;
            memcpy(d, "\",\"", 3); d += 3;
            memcpy(d, key, key_length); d += key_length;
            *d++ = '"';
            os_->bufferCursor = d;
        }
        new (level_stack_.template Push<Level>()) Level(false);
        level_stack_.template Top<Level>()->valueCount = 3;
        return true;
    }

    bool BytesEnvelope(const unsigned char* data, size_t length,
                       bool printable, bool is_bytearray) {
        Prefix();
        const size_t debut = PositionIndex();
        if (is_bytearray)
            WriteRawSmall("{\"__class__\":\"bytearray\",\"__init__\":");
        else
            WriteRawSmall("{\"__class__\":\"bytes\",\"__new__\":");
        const size_t debutCharge = PositionIndex();
        WriteBytesPayload(data, length, printable);
        const size_t finCharge = PositionIndex();
        os_->Put('}');
        IndexEnveloppe(debut, debutCharge, finCharge, printable, is_bytearray);
        return true;
    }

protected:
    // littéral écrit d'un BLOC (memcpy + une seule réservation) : la longueur
    // est celle du tableau, connue à la compilation — l'ancienne boucle Put
    // par caractère payait un test de capacité par octet
    template<size_t N>
    void WriteRawSmall(const char (&s)[N]) {
        os_->RawValue(s, N - 1);
    }

    // bornes d'une enveloppe écrite d'un bloc : ni ses accolades ni la liste
    // [base64,"b64"] de sa charge ne passent par les primitives, il faut donc
    // poser ses deux niveaux à la main — le balayage, lui, les voit comme
    // n'importe quels autres conteneurs. Sert aussi au PrettyWriter.
    void IndexEnveloppe(size_t debut, size_t debutCharge, size_t finCharge,
                        bool printable, bool is_bytearray) {
        if (!index_)
            return;
        index_->ouvre(debut);
        if (!printable) {
            AttendIndex(is_bytearray ? "__init__" : "__new__",
                        is_bytearray ? 8 : 7);
            index_->plat(debutCharge, finCharge);
        }
        index_->ferme(os_->Tell());
    }

    // charge compressée DIFFÉRÉE : le fil d'écriture compresse ET choisit
    // l'étiquette — l'index par deltas absorbe la taille inconnue au dépôt,
    // exactement comme pour l'échappement différé. Hors flux fichier (ou
    // sous le seuil), compression synchrone ici, mêmes octets que la voie
    // hâtive du greffon. La liste [charge,"étiquette"] est écrite à la main :
    // pas de niveau empilé, comme BytesEnvelope.
    bool BloscDiffereEcrit(PyObject* object) {
        BloscDiffere* d = (BloscDiffere*) object;
        if (d->tag[0] != '\0')
            return NumpyDiffereEcrit(d);
        char* buf;
        size_t taille;
        if (PyBytes_CheckExact(d->value)) {   // types exacts garantis par le
            buf = PyBytes_AS_STRING(d->value);              // constructeur
            taille = (size_t) PyBytes_GET_SIZE(d->value);
        } else {
            buf = PyByteArray_AS_STRING(d->value);
            taille = (size_t) PyByteArray_GET_SIZE(d->value);
        }
        OuvreIndex();     // AVANT le dépôt : le compteur de blocs variables
        os_->Put('[');    // doit être relevé sans la charge qui va suivre
        if (!os_->CompresseDiffere(d->value, buf, taille,
                                   d->clevel, d->compcode)) {
            char* trame = nullptr;
            const int csize = sj_differe_compresse_sync(buf, taille,
                                                        d->compcode, d->clevel,
                                                        1, 0, 0, 0, &trame);
            if (csize <= 0) {
                PyErr_Format(PyExc_ValueError,
                             "blosc compression failed (%d)", csize);
                return false;
            }
            if ((size_t) csize < taille) {
                if (os_->RawDataToBase64Owned(trame, (size_t) csize))
                    trame = nullptr;
                else
                    os_->RawDataToBase64((const unsigned char*) trame,
                                         (size_t) csize);
                WriteRawSmall(",\"b64_blosc2\"");
            } else {
                // la compression ne gagne pas : la source part telle quelle
                os_->RawBytesToBase64(d->value);
                WriteRawSmall(",\"b64\"");
            }
            free(trame);
        }
        os_->Put(']');
        FermeIndex();
        return true;
    }

    // charge numpy à étiquette SÉPARÉE (tag non vide) : un argument STRING
    // ordinaire de l'enveloppe — pas de liste, pas de niveau. Différée quand
    // le flux la prend (le fil compresse et poussera la décision pour le
    // bloc Etiquette) ; sinon compression synchrone ici, décision consignée
    // dans d->issue pour l'EtiquetteDiffere qui suit dans les args. Le repli
    // brut repart du tampon d'ORIGINE (d->view), jamais d'une dérivée — le
    // greffon ne diffère que quand c'est vrai.
    bool NumpyDiffereEcrit(BloscDiffere* d) {
        char* buf = (char*) d->view.buf;
        const size_t taille = (size_t) d->view.len;
        if (os_->CompresseDiffere((PyObject*) d, buf, taille, d->clevel,
                                  d->compcode, d->typesize, d->shuffle,
                                  d->blocksize, d->diff_cols, d->tag,
                                  nullptr)) {
            // nullptr : COPIE au dépôt, jamais le tampon de l'appelant — un
            // tableau numpy (même en lecture seule : vue d'une base
            // inscriptible) peut changer après le retour de dump, avant que
            // le fil ne l'ait compressé [DAT-1]
            d->issue = 2;
            return true;
        }
        char* trame = nullptr;
        const int csize = sj_differe_compresse_sync(
            buf, taille, d->compcode, d->clevel, d->typesize, d->shuffle,
            d->blocksize, d->diff_cols, &trame);
        if (csize <= 0) {
            PyErr_Format(PyExc_ValueError,
                         "blosc compression failed (%d)", csize);
            return false;
        }
        if ((size_t) csize < taille) {
            d->issue = 1;
            if (os_->RawDataToBase64Owned(trame, (size_t) csize))
                trame = nullptr;
            else
                os_->RawDataToBase64((const unsigned char*) trame,
                                     (size_t) csize);
        } else {
            // la compression ne gagne pas : la vue déjà épinglée part telle
            // quelle
            d->issue = 0;
            os_->RawDataToBase64((const unsigned char*) buf, taille);
        }
        free(trame);
        return true;
    }

    // l'étiquette séparée : différée si la charge est partie au fil (qui la
    // choisira), sinon décidée par le d->issue posé par la voie synchrone
    bool EtiquetteDiffereEcrit(PyObject* object) {
        BloscDiffere* d = ((EtiquetteDiffere*) object)->source;
        if (d->issue == 2) {
            os_->EtiquetteDifferee(d->tag);
            return true;
        }
        if (d->issue < 0) {
            PyErr_SetString(PyExc_ValueError,
                            "EtiquetteDiffere written before its payload");
            return false;
        }
        const char* tag = d->issue == 1 ? d->tag : "b64";
        const size_t n = strlen(tag);
        char sortie[26];
        sortie[0] = '"';
        memcpy(sortie + 1, tag, n);
        sortie[n + 1] = '"';
        os_->RawValue(sortie, n + 2);
        return true;
    }

    // charge d'un bytes : chaîne ascii imprimable échappée ({tab, LF, CR}
    // ∪ [0x20..0x7E] garanti par l'appelant), ou liste [base64,"b64"]
    void WriteBytesPayload(const unsigned char* data, size_t length,
                           bool printable) {
        if (printable) {
            // réservation UNIQUE au pire cas (2 octets par caractère + les
            // guillemets) : l'ancienne boucle payait un test de capacité par
            // octet écrit
            char* d = os_->Reserve(2 * (size_t) length + 2);
            *d++ = '"';
            for (size_t i = 0; i < length; i++) {
                unsigned char c = data[i];
                switch (c) {
                    case '"':  *d++ = '\\'; *d++ = '"';  break;
                    case '\\': *d++ = '\\'; *d++ = '\\'; break;
                    case '\t': *d++ = '\\'; *d++ = 't';  break;
                    case '\n': *d++ = '\\'; *d++ = 'n';  break;
                    case '\r': *d++ = '\\'; *d++ = 'r';  break;
                    default:   *d++ = static_cast<char>(c); break;
                }
            }
            *d++ = '"';
            os_->bufferCursor = d;
        } else {
            os_->Put('[');
            os_->RawDataToBase64(data, length);
            WriteRawSmall(",\"b64\"]");
        }
    }

public:

    // sous-arbre compact (rapidjson.SingleLine) : le Writer est déjà compact,
    // rien à faire — seules les surcharges du PrettyWriter agissent
    void PushCompact() {}
    void PopCompact() {}
    bool InCompact() const { return true; }
    void MarkMaybeNonAscii() { os_->maybe_non_ascii = true; }

    //! Flush the output stream.
    /*!
        Allows the user to flush the output stream immediately.
     */
    void Flush() {
        os_->Flush();
    }

    static const size_t kDefaultLevelDepth = 32;

protected:
    //! Information for each nested level
    struct Level {
        Level(bool inArray_) : valueCount(0), inArray(inArray_) {}
        size_t valueCount;  //!< number of values in this level
        bool inArray;       //!< true if in array, otherwise in object
    };

    // taille de tranche d'échappement : voir Escape
    static const SizeType SJ_ESCAPE_TRANCHE = 32768;

    // écrit la forme échappée de l'octet ; la place est déjà réservée par
    // l'appelant, qui a pris le pire cas. Les commandes C0 sans forme courte
    // sortent en « \u00xx », comme le veut json — écrites brutes, elles
    // rendaient le document illisible par tout lecteur, le nôtre compris.
    // Même graphie que sj_ref_append_escape, qui échappe les mêmes clés
    // dans les chemins de $ref, et que sjEchappeUn (writerthread.h), qui
    // échappe les grands str différés dans le fil d'écriture.
    static char* EchappeUn(Ch c, char* d) {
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

    // Échappement en UNE traversée : chaque bloc de seize octets est chargé,
    // ÉCRIT dans le tampon de sortie, PUIS testé — au lieu d'être scanné
    // d'abord et recopié ensuite. Sur un bloc propre, de très loin le cas le
    // plus fréquent, le rangement est déjà fait quand le test tombe ; sur un
    // bloc porteur, le curseur de sortie recule sur l'octet fautif, qui est
    // réécrit en deux caractères. Mesuré à PGO égal, sur l'écriture ENTIÈRE de
    // vrais documents : −28 % sur du code source, −29 % sur des lignes courtes
    // porteuses d'échappements, −14 % sur des textes propres de 200 octets,
    // −56 % sur un texte propre d'un mégaoctet, et rien sur un document sans
    // chaînes, qui ne passe pas par ici.
    //
    // Ce que la fusion coûte, c'est d'écrire par blocs de seize alors que la
    // chaîne finit où elle veut : la place est donc réservée EN UNE FOIS, au
    // pire cas (six octets par caractère, la longueur d'un « \u00xx », plus le
    // débordement du dernier bloc), au lieu d'un Reserve par tranche propre.
    // Sur-réservation transitoire, rendue au Flush, et bornée par la tranche.
    bool EscapeTranche(const Ch* str, SizeType length)  {
        char* d = os_->Reserve(6 * (size_t) length + 16);
        SizeType k = 0;
#if defined(__SSE2__)
        const __m128i quote = _mm_set1_epi8('"');
        const __m128i backslash = _mm_set1_epi8('\\');
        const __m128i commande = _mm_set1_epi8(0x1F);
        while (k + 16 <= length) {
            __m128i chunk = _mm_loadu_si128((const __m128i*) (str + k));
            _mm_storeu_si128((__m128i*) d, chunk);
            // « <= 0x1F » se prend en NON SIGNÉ (min_epu8), sans quoi tout
            // octet >= 0x80 — donc chaque caractère accentué — passerait
            // pour une commande. Ce seul test remplace les trois anciennes
            // comparaisons de tabulation, saut de ligne et retour chariot.
            __m128i hits = _mm_or_si128(
                _mm_or_si128(_mm_cmpeq_epi8(chunk, quote),
                             _mm_cmpeq_epi8(chunk, backslash)),
                _mm_cmpeq_epi8(_mm_min_epu8(chunk, commande), chunk));
            int mask = _mm_movemask_epi8(hits);
            if (RAPIDJSON_LIKELY(!mask)) {
                d += 16;
                k += 16;
                continue;
            }
            const SizeType p = (SizeType) __builtin_ctz((unsigned) mask);
            d += p;                     // les octets propres sont déjà rangés
            k += p;
            d = EchappeUn(str[k], d);
            k++;
        }
#endif
        while (k < length) {
            const Ch c = str[k];
            if (RAPIDJSON_UNLIKELY(c == '\\' || c == '"'
                                   || (unsigned char) c <= 0x1F))
                d = EchappeUn(c, d);
            else
                *d++ = c;
            k++;
        }
        os_->bufferCursor = d;
        return true;
    }

    // Le pire cas réservé d'un coup vaut tant qu'il reste petit ; sur un long
    // texte il ferait enfler le tampon de sortie pour rien. Les tranches sont
    // indépendantes — tout ce qui s'échappe est ascii, couper au milieu d'une
    // séquence utf-8 ne change rien à des octets recopiés tels quels.
    bool Escape(const Ch* str, SizeType length)  {
        while (RAPIDJSON_UNLIKELY(length > SJ_ESCAPE_TRANCHE)) {
            EscapeTranche(str, SJ_ESCAPE_TRANCHE);
            str += SJ_ESCAPE_TRANCHE;
            length -= SJ_ESCAPE_TRANCHE;
        }
        return EscapeTranche(str, length);
    }


    // index de position construit au vol : ces quatre primitives sont le seul
    // endroit par où passent les crochets des conteneurs, PrettyWriter compris
    // (il ne redéfinit que ce qu'il y a autour). index_ nul = rien à payer.
    bool WriteStartObject() { OuvreIndex(); os_->Put('{'); return true; }
    bool WriteEndObject()   { os_->Put('}'); FermeIndex(); return true; }
    bool WriteStartArray()  { OuvreIndex(); os_->Put('['); return true; }
    bool WriteEndArray()    { os_->Put(']'); FermeIndex(); return true; }

    void OuvreIndex() { if (index_) index_->ouvre(os_->Tell()); }
    void FermeIndex() { if (index_) index_->ferme(os_->Tell()); }
    // position courante, relevée seulement si un index l'attend
    size_t PositionIndex() const { return index_ ? os_->Tell() : 0; }
    void AttendIndex(const char* key, size_t key_length) {
        if (index_) {
            index_->attente = key;
            index_->attenteLen = key_length;
        }
    }

    void Prefix() {
        //(void)type;
        if (RAPIDJSON_LIKELY(level_stack_.GetSize() != 0)) { // this value is not at root
            Level* level = level_stack_.template Top<Level>();
            if (level->valueCount > 0) {
                if (level->inArray) 
                    os_->Put(','); // add comma if it is not the first element in array
                else  // in object
                    os_->Put((level->valueCount % 2 == 0) ? ',' : ':');
            }
            //if (!level->inArray && level->valueCount % 2 == 0)
            //    RAPIDJSON_ASSERT(type == kStringType);  // if it's in object, then even number should be a name
            level->valueCount++;
        }
        else {
            RAPIDJSON_ASSERT(!hasRoot_);    // Should only has one and only one root.
            hasRoot_ = true;
        }
    }

    // Flush the value if it is the top level one.
    /*bool EndValue(bool ret) {
        if (RAPIDJSON_UNLIKELY(level_stack_.Empty()))   // end of json text
            Flush();
        return ret;
    }*/

    OutputStream* os_;
    internal::Stack<StackAllocator> level_stack_;
    int maxDecimalPlaces_;
    bool hasRoot_;
    // index de position à remplir en écrivant, nullptr quand aucun n'est
    // demandé — c'est-à-dire presque toujours (voir SetIndex)
    SjIndexEcriture* index_ = nullptr;
	Ch hexDigits[16] = { '0', '1', '2', '3', '4', '5', '6', '7', '8', '9', 'A', 'B', 'C', 'D', 'E', 'F' };

private:
    // Prohibit copy constructor & assignment operator.
    Writer(const Writer&);
    Writer& operator=(const Writer&);
};

RAPIDJSON_NAMESPACE_END

#if defined(_MSC_VER) || defined(__clang__)
RAPIDJSON_DIAG_POP
#endif

#endif // RAPIDJSON_RAPIDJSON_H_
