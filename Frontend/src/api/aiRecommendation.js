// Import 'api' របស់អ្នកផ្ទាល់ ជំនួសឲ្យ axios ធម្មតា
import api from './axios'; 

export const getCustomerRecommendations = async (customerId) => {
    try {
        // មិនបាច់ដាក់ Token ទេ ព្រោះ Interceptor របស់អ្នកដាក់ឲ្យស្រាប់ហើយ
        const response = await api.get(`/ai/recommendations/${customerId}`);
        return response.data;
    } catch (error) {
        console.error("Error fetching recommendations:", error);
        return null;
    }
};

export const getPopularProducts = async () => {
    try {
        const response = await api.get('/ai/popular');
        return response.data;
    } catch (error) {
        console.error("Error fetching popular products:", error);
        return null;
    }
};