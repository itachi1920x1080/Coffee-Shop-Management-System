import React, { useState, useEffect } from 'react';
import { getCustomerRecommendations } from '../api/aiRecommendation';

const RecommendationWidget = ({ customerId, onAddToCart }) => {
    const [recommendationData, setRecommendationData] = useState(null);
    const [loading, setLoading] = useState(false);

    useEffect(() => {
        // បើមិនទាន់រើស Customer ទេ មិនបាច់ទាញទិន្នន័យទេ
        if (!customerId) return;

        const fetchRecommendations = async () => {
            setLoading(true);
            const data = await getCustomerRecommendations(customerId);
            setRecommendationData(data);
            setLoading(false);
        };

        fetchRecommendations();
    }, [customerId]);

    // បិទមិនបង្ហាញ UI ប្រសិនបើគ្មាន customerId
    if (!customerId) return null;

    const getImageUrl = (imagePath) => {
        if (!imagePath) return "https://via.placeholder.com/150?text=No+Image";
        return `http://127.0.0.1:8000${imagePath}`; 
    };

    return (
        <div className="bg-white p-5 rounded-xl shadow-sm border border-gray-100 mt-6 mb-6">
            <div className="flex items-center mb-4">
                <span className="text-2xl mr-2">🤖</span>
                <h3 className="text-lg font-bold text-gray-800">
                    Recommended For You
                </h3>
                {recommendationData?.type === "cold_start" && (
                    <span className="ml-3 text-xs bg-orange-100 text-orange-700 px-2 py-1 rounded-full">
                        🔥 Popular Picks
                    </span>
                )}
            </div>
            
            {loading ? (
                <div className="flex justify-center items-center py-4">
                    <p className="text-gray-500 animate-pulse">កំពុងវិភាគចំណូលចិត្តអតិថិជន...</p>
                </div>
            ) : !recommendationData || !recommendationData.recommendations.length ? (
                <p className="text-gray-500 text-sm">មិនទាន់មានទិន្នន័យណែនាំទេ</p>
            ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
                    {recommendationData.recommendations.map((item) => (
                        <div 
                            key={item.menu_id} 
                            onClick={() => onAddToCart && onAddToCart({
                                id: item.menu_id,
                                name: item.name,
                                price: item.price,
                                image: item.image
                            })}
                            className="cursor-pointer border border-blue-100 bg-blue-50/30 hover:bg-blue-100 hover:border-blue-300 transition p-3 rounded-xl flex flex-col justify-between items-center text-center"
                        >
                            <img 
                                src={getImageUrl(item.image)} 
                                alt={item.name} 
                                className="w-20 h-20 object-cover rounded-full shadow-sm mb-2"
                            />
                            <div className="w-full">
                                <h4 className="font-bold text-gray-800 text-sm truncate">{item.name}</h4>
                                <p className="text-orange-600 font-bold mt-1">${item.price?.toFixed(2) || "0.00"}</p>
                                <p className="text-[10px] text-gray-500 mt-1 italic line-clamp-2">"{item.reason}"</p>
                            </div>
                            <div className="mt-2 w-full">
                                <span className="inline-block bg-blue-600 text-white text-[10px] px-2 py-1 rounded font-bold w-full">
                                    {item.score}% Match
                                </span>
                            </div>
                        </div>
                    ))}
                </div>
            )}
        </div>
    );
};

export default RecommendationWidget;