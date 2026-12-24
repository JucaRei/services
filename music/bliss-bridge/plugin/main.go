// bliss navidrome plugin: maps Navidrome's metadata agent calls
// (similar songs / artists + OpenSubsonic sonicSimilarity) to the local
// bliss-bridge HTTP API. Structure mirrors the AudioMuse-AI Navidrome plugin.
package main

import (
	"encoding/json"
	"fmt"
	"net/url"
	"strconv"

	"bliss-navidrome-plugin/sonicsimilarity"
	"github.com/navidrome/navidrome/plugins/pdk/go/host"
	"github.com/navidrome/navidrome/plugins/pdk/go/metadata"
	"github.com/navidrome/navidrome/plugins/pdk/go/pdk"
)

const (
	configAPIURL       = "apiUrl"
	defaultAPIURL      = "http://127.0.0.1:8110"
	defaultTrackCount  = 10
	defaultArtistCount = 10
	defaultPathSteps   = 25
)

var (
	_ metadata.SimilarSongsByTrackProvider  = (*blissPlugin)(nil)
	_ metadata.SimilarSongsByAlbumProvider  = (*blissPlugin)(nil)
	_ metadata.SimilarSongsByArtistProvider = (*blissPlugin)(nil)
	_ metadata.SimilarArtistsProvider       = (*blissPlugin)(nil)
	_ metadata.ArtistTopSongsProvider       = (*blissPlugin)(nil)
	_ sonicsimilarity.SonicSimilarity       = (*blissPlugin)(nil)
)

type trackResponse struct {
	ItemID     string  `json:"item_id"`
	Title      string  `json:"title"`
	Author     string  `json:"author"`
	Album      string  `json:"album"`
	Duration   float64 `json:"duration"`
	Distance   float64 `json:"distance"`
	Similarity float64 `json:"similarity"`
}

type artistResponse struct {
	ArtistID   string  `json:"artist_id"`
	Artist     string  `json:"artist"`
	Similarity float64 `json:"similarity"`
}

type blissPlugin struct{}

func init() {
	metadata.Register(&blissPlugin{})
	sonicsimilarity.Register(&blissPlugin{})
}

func apiBase() string {
	if value, ok := pdk.GetConfig(configAPIURL); ok && value != "" {
		return value
	}
	return defaultAPIURL
}

func getJSON(path string, params url.Values) ([]byte, error) {
	apiURL := fmt.Sprintf("%s%s?%s", apiBase(), path, params.Encode())
	resp, err := host.HTTPSend(host.HTTPRequest{Method: "GET", URL: apiURL})
	if err != nil {
		return nil, fmt.Errorf("bliss-bridge request failed: %w", err)
	}
	if resp == nil {
		return nil, fmt.Errorf("bliss-bridge returned an empty response")
	}
	if resp.StatusCode != 200 {
		return nil, fmt.Errorf("bliss-bridge returned status %d", resp.StatusCode)
	}
	return resp.Body, nil
}

func similarTracks(itemID string, count int) ([]trackResponse, error) {
	if count <= 0 {
		count = defaultTrackCount
	}
	params := url.Values{}
	params.Set("item_id", itemID)
	params.Set("n", strconv.Itoa(count))
	body, err := getJSON("/api/similar_tracks", params)
	if err != nil {
		return nil, err
	}
	var tracks []trackResponse
	if err := json.Unmarshal(body, &tracks); err != nil {
		return nil, fmt.Errorf("bliss-bridge similar_tracks parse: %w", err)
	}
	return tracks, nil
}

func toSongRefs(tracks []trackResponse) []metadata.SongRef {
	songs := make([]metadata.SongRef, 0, len(tracks))
	for _, track := range tracks {
		if track.ItemID == "" {
			continue
		}
		songs = append(songs, metadata.SongRef{
			ID:       track.ItemID,
			Name:     track.Title,
			Artist:   track.Author,
			Album:    track.Album,
			Duration: float32(track.Duration),
		})
	}
	return songs
}

func (p *blissPlugin) GetSimilarSongsByTrack(input metadata.SimilarSongsByTrackRequest) (*metadata.SimilarSongsResponse, error) {
	if input.ID == "" {
		return nil, fmt.Errorf("song id is required")
	}
	tracks, err := similarTracks(input.ID, int(input.Count))
	if err != nil {
		return nil, err
	}
	return &metadata.SimilarSongsResponse{Songs: toSongRefs(tracks)}, nil
}

func (p *blissPlugin) GetSimilarSongsByArtist(input metadata.SimilarSongsByArtistRequest) (*metadata.SimilarSongsResponse, error) {
	if input.ID == "" {
		return nil, fmt.Errorf("artist id is required")
	}
	count := int(input.Count)
	if count <= 0 {
		count = defaultTrackCount
	}
	params := url.Values{}
	params.Set("artist_id", input.ID)
	params.Set("count", strconv.Itoa(count))
	body, err := getJSON("/api/artist_tracks", params)
	if err != nil {
		return nil, err
	}
	var tracks []trackResponse
	if err := json.Unmarshal(body, &tracks); err != nil {
		return nil, fmt.Errorf("bliss-bridge artist_tracks parse: %w", err)
	}
	return &metadata.SimilarSongsResponse{Songs: toSongRefs(tracks)}, nil
}

func (p *blissPlugin) GetSimilarSongsByAlbum(input metadata.SimilarSongsByAlbumRequest) (*metadata.SimilarSongsResponse, error) {
	if input.ID == "" {
		return nil, fmt.Errorf("album id is required")
	}
	count := int(input.Count)
	if count <= 0 {
		count = defaultTrackCount
	}
	params := url.Values{}
	params.Set("album_id", input.ID)
	params.Set("count", strconv.Itoa(count))
	body, err := getJSON("/api/similar_album_tracks", params)
	if err != nil {
		return nil, err
	}
	var tracks []trackResponse
	if err := json.Unmarshal(body, &tracks); err != nil {
		return nil, fmt.Errorf("bliss-bridge similar_album_tracks parse: %w", err)
	}
	return &metadata.SimilarSongsResponse{Songs: toSongRefs(tracks)}, nil
}

func (p *blissPlugin) GetArtistTopSongs(input metadata.TopSongsRequest) (*metadata.TopSongsResponse, error) {
	if input.ID == "" {
		return nil, fmt.Errorf("artist id is required")
	}
	count := int(input.Count)
	if count <= 0 {
		count = defaultTrackCount
	}
	params := url.Values{}
	params.Set("artist_id", input.ID)
	params.Set("count", strconv.Itoa(count))
	body, err := getJSON("/api/artist_top_tracks", params)
	if err != nil {
		return nil, err
	}
	var tracks []trackResponse
	if err := json.Unmarshal(body, &tracks); err != nil {
		return nil, fmt.Errorf("bliss-bridge artist_top_tracks parse: %w", err)
	}
	return &metadata.TopSongsResponse{Songs: toSongRefs(tracks)}, nil
}

func (p *blissPlugin) GetSimilarArtists(input metadata.SimilarArtistsRequest) (*metadata.SimilarArtistsResponse, error) {
	if input.ID == "" {
		return nil, fmt.Errorf("artist id is required")
	}
	limit := int(input.Limit)
	if limit <= 0 {
		limit = defaultArtistCount
	}
	params := url.Values{}
	params.Set("artist_id", input.ID)
	params.Set("n", strconv.Itoa(limit))
	body, err := getJSON("/api/similar_artists", params)
	if err != nil {
		return nil, err
	}
	var artists []artistResponse
	if err := json.Unmarshal(body, &artists); err != nil {
		return nil, fmt.Errorf("bliss-bridge similar_artists parse: %w", err)
	}
	res := &metadata.SimilarArtistsResponse{Artists: make([]metadata.ArtistRef, 0, len(artists))}
	for _, a := range artists {
		if a.ArtistID == "" || a.ArtistID == input.ID {
			continue
		}
		res.Artists = append(res.Artists, metadata.ArtistRef{ID: a.ArtistID, Name: a.Artist})
	}
	return res, nil
}

func normalizeSimilarity(similarity float64) float64 {
	if similarity < 0 {
		return -1
	}
	if similarity > 1 {
		return 1
	}
	return similarity
}

func (p *blissPlugin) GetSonicSimilarTracks(input sonicsimilarity.GetSonicSimilarTracksRequest) (sonicsimilarity.SonicSimilarityResponse, error) {
	if input.Song.ID == "" {
		return sonicsimilarity.SonicSimilarityResponse{}, fmt.Errorf("song.id is required")
	}
	count := int(input.Count)
	if count <= 0 {
		count = defaultTrackCount
	}
	tracks, err := similarTracks(input.Song.ID, count)
	if err != nil {
		return sonicsimilarity.SonicSimilarityResponse{}, err
	}
	matches := make([]sonicsimilarity.SonicMatch, 0, len(tracks))
	for _, track := range tracks {
		matches = append(matches, sonicsimilarity.SonicMatch{
			Song: metadata.SongRef{
				ID:       track.ItemID,
				Name:     track.Title,
				Artist:   track.Author,
				Album:    track.Album,
				Duration: float32(track.Duration),
			},
			Similarity: normalizeSimilarity(track.Similarity),
		})
	}
	return sonicsimilarity.SonicSimilarityResponse{Matches: matches}, nil
}

func (p *blissPlugin) FindSonicPath(input sonicsimilarity.FindSonicPathRequest) (sonicsimilarity.SonicSimilarityResponse, error) {
	if input.StartSong.ID == "" || input.EndSong.ID == "" {
		return sonicsimilarity.SonicSimilarityResponse{}, fmt.Errorf("startSong.id and endSong.id are required")
	}
	count := int(input.Count)
	if count <= 0 {
		count = defaultPathSteps
	}
	params := url.Values{}
	params.Set("start_item_id", input.StartSong.ID)
	params.Set("end_item_id", input.EndSong.ID)
	params.Set("count", strconv.Itoa(count))
	body, err := getJSON("/api/find_path", params)
	if err != nil {
		return sonicsimilarity.SonicSimilarityResponse{}, err
	}
	var tracks []trackResponse
	if err := json.Unmarshal(body, &tracks); err != nil {
		return sonicsimilarity.SonicSimilarityResponse{}, fmt.Errorf("bliss-bridge find_path parse: %w", err)
	}
	matches := make([]sonicsimilarity.SonicMatch, 0, len(tracks))
	for i, track := range tracks {
		similarity := track.Similarity
		if i == 0 || i == len(tracks)-1 {
			similarity = -1.0
		}
		matches = append(matches, sonicsimilarity.SonicMatch{
			Song: metadata.SongRef{
				ID:       track.ItemID,
				Name:     track.Title,
				Artist:   track.Author,
				Album:    track.Album,
				Duration: float32(track.Duration),
			},
			Similarity: similarity,
		})
	}
	return sonicsimilarity.SonicSimilarityResponse{Matches: matches}, nil
}

func main() {}
