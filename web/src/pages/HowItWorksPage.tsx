import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useCurrentEdition } from "../api/hooks";
import { usePageTitle } from "../components/usePageTitle";
import { editionPath, Participants } from "../components/EditionView";
import { formatEditionDate, formatHour } from "../lib/format";
import styles from "./HowItWorksPage.module.css";

const TITLE = "Comment ça marche";

const SECTIONS = [
  { id: "cycle", title: "Le cycle d’une journée" },
  { id: "regroupement", title: "Comment les articles sont regroupés" },
  { id: "hasard", title: "Comment fonctionne le tirage au hasard" },
  { id: "recents-themes", title: "« Récents » et « Par thème »" },
  { id: "agregation", title: "Comment les unes sont agrégées" },
  { id: "ia", title: "Les utilisateurs IA : un point de départ" },
  { id: "compteurs", title: "Pourquoi les compteurs sont cachés pendant la composition" },
  { id: "compte", title: "Pourquoi un compte est nécessaire" },
  { id: "limites", title: "Ce qui n’existe pas encore" },
  { id: "participation", title: "La participation à la dernière édition" },
];

function Section({ id, children }: { id: string; children: ReactNode }) {
  const title = SECTIONS.find((s) => s.id === id)!.title;
  return (
    <section className={styles.section} aria-labelledby={`t-${id}`} id={id}>
      <h2 id={`t-${id}`}>
        {title}
        <a className={styles.anchor} href={`#${id}`} aria-label={`Lien vers la section « ${title} »`}>
          #
        </a>
      </h2>
      {children}
    </section>
  );
}

/** Explication de la méthode (contrat V2) : cycle, regroupement, tirage, agrégation, transparence. */
export default function HowItWorksPage() {
  const h1 = usePageTitle(TITLE);
  const current = useCurrentEdition();
  const edition = current.data?.edition ?? null;
  const nextClose = current.data?.next_close_at;
  const localHour = nextClose ? formatHour(nextClose) : "";

  return (
    <article className={styles.page}>
      <h1 ref={h1} tabIndex={-1}>{TITLE}</h1>
      <p className={styles.lead}>
        Citizen News ne décide pas de ce qui compte. Chaque jour, des citoyens choisissent dix sujets parmi ceux que les médias ont traités, et
        leurs choix, additionnés, forment la une du lendemain. Voici, sans jargon, comment cela se passe.
      </p>

      <nav className={styles.toc} aria-label="Sommaire de la page">
        <h2>Sommaire</h2>
        <ol>
          {SECTIONS.map((s) => (
            <li key={s.id}>
              <a href={`#${s.id}`}>{s.title}</a>
            </li>
          ))}
        </ol>
      </nav>

      <Section id="cycle">
        <ol>
          <li>
            Tout au long de la journée, nous collectons les articles publiés par les médias que nous suivons, puis nous les <strong>regroupons
            par sujet</strong>.
          </li>
          <li>
            Jusqu’à 17 h (heure de Paris), chaque citoyen compose <strong>sa une</strong> : <strong>dix sujets</strong> au plus, tous de même poids,
            sans ordre.
          </li>
          <li>
            À la clôture, nous <strong>agrégeons</strong> toutes les unes et publions <strong>la une citoyenne</strong>. Elle est ensuite{" "}
            <strong>figée jusqu’au lendemain</strong> : elle ne change plus.
          </li>
        </ol>
        <p className={styles.note}>
          <strong>Heure de clôture : 17 h, heure de Paris.</strong>
          {localHour && (
            <>
              {" "}
              Sur votre appareil, la prochaine clôture a lieu à{" "}
              <time dateTime={nextClose}>{localHour}</time> (heure locale).
            </>
          )}
        </p>
        <p>
          Après la clôture, la composition s’ouvre pour l’édition suivante, avec une une vide : une une composée après 17 h compte
          donc pour la une du <strong>lendemain</strong>. La page « Composer » indique toujours l’édition visée et son heure de clôture.
        </p>
        <p>
          Sans compte, votre une reste un <strong>brouillon</strong> sur votre appareil. À la connexion, il rejoint votre une s’il
          n’y en a pas encore pour cette édition ; si vous en aviez déjà composé une, nous vous demandons laquelle garder (ou de les
          fusionner) : rien n’est remplacé sans votre accord.
        </p>
        <p>
          Connecté·e, vous retrouvez vos unes passées dans <strong>« Mes unes »</strong>, avec, pour chaque sujet, s’il est entré
          dans la une citoyenne.
        </p>
      </Section>

      <Section id="regroupement">
        <p>
          Nous comparons le texte des articles (leur titre et leur début) : deux articles qui parlent du même événement se ressemblent par les
          mots qu’ils emploient. Les articles très proches sont rangés dans le même sujet. C’est un calcul de <strong>similarité de
          texte</strong>, sans avis éditorial.
        </p>
        <ul>
          <li>
            <strong>Un sujet doit être couvert par au moins 2 médias différents</strong>. Un article que personne d’autre ne reprend n’est pas un
            sujet.
          </li>
          <li>
            <strong>Les sujets du jour</strong> : pour la une d’un jour, ceux dont au moins 2 médias différents ont parlé depuis la veille à
            midi. La liste s’ouvre à 17 h la veille avec peu de sujets, puis se remplit dans la soirée, la nuit et la matinée.
          </li>
          <li>
            <strong>Un sujet ne quitte jamais la liste pendant la journée</strong> : tout sujet que vous choisissez compte à la clôture. La
            liste repart de zéro avec l’édition suivante, à 17 h.
          </li>
        </ul>
      </Section>

      <Section id="hasard">
        <p>
          L’onglet <strong>« Au hasard »</strong> évite de montrer toujours les mêmes sujets en premier.
        </p>
        <ul>
          <li>Chaque personne reçoit <strong>son propre ordre</strong>, tiré d’une graine créée au début de sa visite (une session de navigation).</li>
          <li>
            <strong>Chaque sujet a la même chance</strong> d’arriver en tête : aucune pondération, ni par popularité, ni par média, ni par
            fraîcheur.
          </li>
          <li>
            <strong>Aucune répétition</strong> pendant la session : un sujet déjà passé sous vos yeux vient avant les autres dans votre liste, et
            n’est pas retiré au hasard une seconde fois.
          </li>
          <li>Quand un nouveau sujet apparaît, il s’insère <strong>au hasard</strong> parmi ceux que vous n’avez pas encore vus.</li>
        </ul>
      </Section>

      <Section id="recents-themes">
        <h3>Récents</h3>
        <p>Les sujets classés selon leur date de dernière mise à jour, du plus récent au plus ancien.</p>
        <h3>Par thème</h3>
        <p>
          Chaque sujet reçoit <strong>un thème parmi huit</strong> : Politique, International, Économie, Société, Environnement, Sciences et
          tech, Culture, Sport. Ce thème est choisi par <strong>un modèle d’IA</strong>, d’après le titre du sujet et ceux des articles qui en
          parlent ; il sert seulement à parcourir le bassin et ne change rien au score. Seuls les thèmes qui ont des sujets aujourd’hui sont
          proposés, avec leur nombre de sujets ; dans un thème, les sujets sont classés comme dans « Récents ». Un sujet tout juste apparu
          peut attendre quelques minutes avant d’être classé : il est déjà dans « Au hasard » et « Récents ».
        </p>
        <p>Un sujet que vous avez déjà dans votre une reste dans la liste, marqué « Dans ma une ».</p>
      </Section>

      <Section id="agregation">
        <p>
          Le <strong>score</strong> d’un sujet est le nombre de citoyens qui l’ont mis dans leur une. Un citoyen ne compte qu’une fois par
          sujet ; tous les sujets d’une une pèsent autant.
        </p>
        <p>La une publiée retient <strong>les dix premiers sujets</strong>, ayant au moins une approbation. En cas d’égalité de score :</p>
        <ol>
          <li>le sujet couvert par <strong>le plus grand nombre de médias</strong> passe devant ;</li>
          <li>sinon, celui dont la <strong>mise à jour est la plus récente</strong> ;</li>
          <li>sinon, un <strong>ordre fixe</strong> (l’identifiant du sujet) départage, pour que le résultat ne dépende jamais du hasard.</li>
        </ol>
        <p>
          La une publiée indique, pour chaque sujet, le nombre d’approbations et la <strong>proportion</strong> des unes qui le contiennent.
        </p>
      </Section>

      <Section id="ia">
        <p>
          Avec peu de participants, une une collective dépend trop de quelques personnes. Pour lui donner un <strong>point de départ</strong>{" "}
          raisonnable, Citizen News fait participer <strong>seize utilisateurs IA</strong>, présentés comme tels. Chacun représente un profil
          d’électeurs français <strong>inspiré par</strong> la typologie de l’institut{" "}
          <a href="https://cluster17.com/les-clusters/" target="_blank" rel="noopener noreferrer">
            Cluster17
          </a>{" "}
          (des « Multiculturalistes » aux « Identitaires »), afin que la diversité des sensibilités soit représentée dès le premier jour.
        </p>
        <ul>
          <li>
            Une heure avant la clôture, chacun choisit au plus dix sujets du jour, avec une courte raison. C’est tout : ils n’écrivent rien
            d’autre.
          </li>
          <li>
            Chacun <strong>compte exactement comme un citoyen</strong> : une une, une approbation par sujet choisi. Avec 20 citoyens, ils pèsent encore beaucoup ;
            avec 2 000, seize voix deviennent <strong>négligeables</strong>. C’est voulu : ils s’effacent à mesure que vous arrivez.
          </li>
          <li>
            Chaque une publiée indique combien de ses participants sont des utilisateurs IA.
          </li>
          <li>
            Leurs choix sont cachés jusqu’à la clôture, comme les compteurs, puis publiés avec leurs raisons sur{" "}
            <Link to="/ia">la page des utilisateurs IA</Link>.
          </li>
          <li>
            Chaque cluster pèse une voix, quelle que soit sa taille réelle. Ce sont des personnages joués par un modèle d’IA, pas des
            personnes : ils ne parlent ni au nom de Cluster17 ni à celui d’électeurs réels.
          </li>
        </ul>
      </Section>

      <Section id="compteurs">
        <p>
          Pendant la composition, <strong>aucun compteur n’est visible</strong> : ni le nombre de citoyens qui ont choisi un sujet, ni un
          classement provisoire. Ainsi chacun choisit ce qui lui paraît important, sans suivre la foule (le conformisme). Les compteurs
          apparaissent <strong>avec la une publiée</strong>.
        </p>
      </Section>

      <Section id="compte">
        <ul>
          <li>Il faut <strong>une une par personne et par jour</strong> : le compte garantit qu’on ne compte pas deux fois la même personne.</li>
          <li>La connexion se fait par un <strong>lien magique envoyé par e-mail</strong> : pas de mot de passe à retenir.</li>
          <li>Les actions sont <strong>limitées en débit</strong> pour freiner les abus automatiques.</li>
          <li>Vous pouvez parcourir les sujets sans compte ; le brouillon de votre une est retrouvé à la connexion.</li>
        </ul>
        <p>Les e-mails ne sont jamais publiés ; la une collective n’affiche que des totaux.</p>
      </Section>

      <Section id="limites">
        <p>Citizen News est jeune. Soyons francs sur ce qui manque :</p>
        <ul>
          <li>
            <strong>Pas de détection avancée de manipulation</strong> : nous limitons les abus (un compte, une une par jour, limitation de débit),
            mais nous ne repérons pas encore les campagnes coordonnées.
          </li>
          <li><strong>Pas de recherche</strong> pour le moment.</li>
        </ul>
      </Section>

      <Section id="participation">
        {current.isPending && <p role="status">Chargement…</p>}
        {edition ? (
          <p>
            La dernière une, celle du <Link to={editionPath(edition.date)}>{formatEditionDate(edition.date)}</Link>, a réuni{" "}
            <strong>
              <Participants total={edition.participants} ai={edition.ai_participants} />
            </strong>
            .{" "}
            <Link to="/archives">Voir l’archive des éditions</Link>.
          </p>
        ) : (
          !current.isPending && (
            <p>
              Aucune une n’a encore été publiée. Les participants de chaque édition seront comptés ici dès la première. Les unes passées
              seront rangées dans <Link to="/archives">l’archive</Link>.
            </p>
          )
        )}
      </Section>

      <p className={styles.cta}>
        <Link to="/composer">Composer ma une</Link>
        <Link to="/archives">Voir les archives</Link>
      </p>
    </article>
  );
}
